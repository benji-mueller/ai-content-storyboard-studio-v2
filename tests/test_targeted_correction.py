"""Offline tests for targeted narration correction."""

from __future__ import annotations

import json
from copy import deepcopy
from pathlib import Path

import pytest
from pydantic import ValidationError

from src.input_validation import load_input_file
from src.output_validation import StoryboardResponse
from src.production_correction import run_bounded_correction
from src.production_validation import (
    INITIAL_PRODUCTION_PROFILE,
    ProductionValidationResult,
    calculate_scene_narration_budget,
    validate_production,
)
from src.targeted_correction import (
    TargetedCorrectionError,
    TargetedCorrectionResponse,
    build_targeted_plan,
    conservative_target_words,
    merge_targeted_response,
    parse_targeted_response,
)


PROJECT_ROOT = Path(__file__).resolve().parents[1]
INPUT_PATH = PROJECT_ROOT / "examples" / "input_valid.json"
CREATIVE_005_RUN = PROJECT_ROOT / "evidence" / "runs" / "CREATIVE-005-20261217T151328382074Z-8e563814"


def narration(words: int) -> str:
    return " ".join(f"word{index}" for index in range(words))


def make_storyboard(counts: list[int]) -> StoryboardResponse:
    return StoryboardResponse.model_validate(
        {
            "status": "success",
            "title": "Targeted correction test",
            "scenes": [
                {
                    "scene_number": number,
                    "scene_title": f"Scene {number}",
                    "duration_seconds": 10,
                    "shot_type": "medium_shot",
                    "visual_direction": f"Show scene {number}.",
                    "narration": narration(count),
                    "on_screen_text": f"Text {number}",
                    "source_quote": None,
                }
                for number, count in enumerate(counts, start=1)
            ],
            "warnings": ["Human review required."],
        }
    )


def production(storyboard: StoryboardResponse) -> ProductionValidationResult:
    return validate_production(
        storyboard,
        INITIAL_PRODUCTION_PROFILE,
        creative_brief_duration_seconds=60,
    )


def test_conservative_targets_use_decimal_floor() -> None:
    assert conservative_target_words(13) == 11
    assert conservative_target_words(17) == 14
    assert conservative_target_words(20) == 17
    assert conservative_target_words(19) == 16


def test_single_failing_scene_selects_only_that_scene() -> None:
    storyboard = make_storyboard([18, 10, 10, 10, 10, 10])
    plan = build_targeted_plan(storyboard, production(storyboard), INITIAL_PRODUCTION_PROFILE)

    assert plan.target_scene_numbers == [1]
    assert plan.scenes[0].hard_word_budget == 17
    assert plan.scenes[0].conservative_target_words == 14
    assert plan.scenes[0].requested_target_words == 14
    assert plan.scenes[0].requested_reduction == 4


def test_multiple_failing_scenes_are_selected_deterministically() -> None:
    storyboard = make_storyboard([18, 19, 10, 10, 10, 10])
    plan = build_targeted_plan(storyboard, production(storyboard), INITIAL_PRODUCTION_PROFILE)
    assert plan.target_scene_numbers == [1, 2]
    assert plan.projected_total_words == 68


def test_total_only_violation_allocates_targets_to_satisfy_hard_total() -> None:
    storyboard = make_storyboard([17, 17, 17, 17, 17, 17])
    plan = build_targeted_plan(storyboard, production(storyboard), INITIAL_PRODUCTION_PROFILE)

    assert plan.current_total_words == 102
    assert plan.conservative_total_target_words == 85
    assert plan.projected_total_words <= 100
    assert plan.target_scene_numbers == [1, 2, 3, 4, 5, 6]
    assert all(scene.requested_target_words == 14 for scene in plan.scenes)


def test_creative_005_historical_evidence_selects_total_and_scene_targets() -> None:
    input_data = load_input_file(CREATIVE_005_RUN / "01_input.json")
    response = json.loads((CREATIVE_005_RUN / "03_llm_response.json").read_text(encoding="utf-8"))
    storyboard = StoryboardResponse.model_validate(json.loads(response["content"]))
    result = validate_production(
        storyboard,
        INITIAL_PRODUCTION_PROFILE,
        creative_brief_duration_seconds=input_data.creative_brief.duration_seconds,
    )
    plan = build_targeted_plan(storyboard, result, INITIAL_PRODUCTION_PROFILE)

    assert result.passed is False
    assert plan.target_scene_numbers == [1, 4, 5]
    assert plan.projected_total_words <= 100


@pytest.mark.parametrize(
    "response",
    [
        {"replacements": [{"scene_number": 1, "narration": "one"}]},
        {"replacements": [{"scene_number": 1, "narration": "one"}, {"scene_number": 1, "narration": "two"}]},
        {"replacements": [{"scene_number": 9, "narration": "one"}]},
        {"replacements": [{"scene_number": 1, "narration": "   "}]},
        {"replacements": [{"scene_number": "1", "narration": "one"}]},
        {"replacements": [{"scene_number": 1, "narration": "one", "extra": "no"}]},
        {"replacements": [{"scene_number": 1, "narration": "one"}], "unexpected": True},
    ],
)
def test_invalid_targeted_responses_are_rejected(response: dict) -> None:
    if response.get("replacements") == [{"scene_number": 1, "narration": "one"}] and "unexpected" not in response:
        with pytest.raises(TargetedCorrectionError, match="scene set mismatch"):
            parse_targeted_response(response, {1, 2})
    else:
        with pytest.raises((TargetedCorrectionError, ValidationError)):
            parse_targeted_response(response, {1, 2})


def test_merge_preserves_unchanged_fields_and_changes_only_targeted_narration() -> None:
    storyboard = make_storyboard([18, 10, 10, 10, 10, 10])
    plan = build_targeted_plan(storyboard, production(storyboard), INITIAL_PRODUCTION_PROFILE)
    before = deepcopy(storyboard.model_dump())
    merged, merge_result = merge_targeted_response(
        storyboard,
        {"replacements": [{"scene_number": 1, "narration": "one two three four five six seven eight nine ten eleven twelve thirteen fourteen"}]},
        plan,
    )

    assert merge_result["changed_fields"] == ["scenes[1].narration"]
    assert merged["scenes"][0]["narration"] != before["scenes"][0]["narration"]
    for index in range(1, 6):
        assert merged["scenes"][index] == before["scenes"][index]
    assert merged["scenes"][0]["duration_seconds"] == before["scenes"][0]["duration_seconds"]
    assert merged["warnings"] == before["warnings"]


def test_targeted_correction_succeeds_and_preserves_full_validation() -> None:
    input_data = load_input_file(INPUT_PATH)
    initial = make_storyboard([18, 10, 10, 10, 10, 10])

    def revision(request):
        assert request.correction_strategy == "targeted_narration"
        assert request.target_scene_numbers == [1]
        return {"replacements": [{"scene_number": 1, "narration": narration(14)}]}

    result = run_bounded_correction(
        input_data,
        initial,
        profile=INITIAL_PRODUCTION_PROFILE,
        revision_function=revision,
        correction_strategy="targeted_narration",
    )

    assert result.accepted is True
    assert result.correction_attempts_used == 1
    assert result.final_storyboard is not None
    assert result.attempts[-1].merge_result["changed_fields"] == ["scenes[1].narration"]
    assert result.attempts[-1].production_validation.passed is True


def test_no_progress_terminates_early() -> None:
    input_data = load_input_file(INPUT_PATH)
    initial = make_storyboard([18, 10, 10, 10, 10, 10])
    calls = 0

    def revision(request):
        nonlocal calls
        calls += 1
        return {"replacements": [{"scene_number": 1, "narration": narration(18)}]}

    result = run_bounded_correction(
        input_data,
        initial,
        revision_function=revision,
        correction_strategy="targeted_narration",
    )

    assert calls == 1
    assert result.accepted is False
    assert result.termination_reason == "no_progress"
    assert result.attempts[-1].no_progress is True


def test_targeted_correction_exhausts_two_progressing_attempts() -> None:
    input_data = load_input_file(INPUT_PATH)
    initial = make_storyboard([30, 10, 10, 10, 10, 10])
    calls = 0

    def revision(request):
        nonlocal calls
        calls += 1
        return {"replacements": [{"scene_number": 1, "narration": narration(25 if calls == 1 else 20)}]}

    result = run_bounded_correction(
        input_data,
        initial,
        revision_function=revision,
        correction_strategy="targeted_narration",
    )

    assert calls == 2
    assert result.accepted is False
    assert result.termination_reason == "maximum_correction_attempts_reached"
    assert [attempt.attempt_number for attempt in result.attempts] == [0, 1, 2]


def test_targeted_strategy_stops_for_non_narration_violations() -> None:
    input_data = load_input_file(INPUT_PATH)
    initial = make_storyboard([10, 10, 10, 10, 10, 10])
    initial_data = initial.model_dump()
    initial_data["scenes"][0]["duration_seconds"] = 9
    initial = StoryboardResponse.model_validate(initial_data)
    calls = 0

    def revision(request):
        nonlocal calls
        calls += 1
        return {"replacements": []}

    result = run_bounded_correction(
        input_data,
        initial,
        revision_function=revision,
        correction_strategy="targeted_narration",
    )

    assert result.accepted is False
    assert result.termination_reason == "targeted_correction_not_applicable"
    assert calls == 0


def test_full_storyboard_strategy_remains_default_and_backward_compatible() -> None:
    input_data = load_input_file(INPUT_PATH)
    initial = make_storyboard([18, 10, 10, 10, 10, 10])
    calls = []

    def revision(request):
        calls.append(request)
        return make_storyboard([10, 10, 10, 10, 10, 10])

    result = run_bounded_correction(input_data, initial, revision_function=revision)

    assert result.accepted is True
    assert calls[0].correction_strategy == "full_storyboard"
    assert calls[0].target_scene_numbers == []
