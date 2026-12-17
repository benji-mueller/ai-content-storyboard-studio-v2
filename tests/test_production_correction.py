"""Offline tests for the bounded V2 production correction controller."""

from copy import deepcopy
import json
from pathlib import Path

import pytest

from src.input_validation import InputData, load_input_file
from src.output_validation import StoryboardResponse
from src.production_correction import (
    CorrectionResult,
    run_bounded_correction,
)
from src.production_validation import INITIAL_PRODUCTION_PROFILE, ProductionProfile


PROJECT_ROOT = Path(__file__).resolve().parents[1]
INPUT_PATH = PROJECT_ROOT / "examples" / "input_valid.json"


def valid_input() -> InputData:
    return load_input_file(INPUT_PATH)


def narration(words: int) -> str:
    return " ".join(f"word{index}" for index in range(words))


def make_storyboard(words_per_scene: int = 10) -> StoryboardResponse:
    return StoryboardResponse.model_validate(
        {
            "status": "success",
            "title": "Correction test storyboard",
            "scenes": [
                {
                    "scene_number": number,
                    "scene_title": f"Scene {number}",
                    "duration_seconds": 10,
                    "shot_type": "medium_shot",
                    "visual_direction": "Show the camera.",
                    "narration": narration(words_per_scene),
                    "on_screen_text": "Camera step",
                    "source_quote": None,
                }
                for number in range(1, 7)
            ],
            "warnings": [],
        }
    )


def failing_storyboard() -> StoryboardResponse:
    return make_storyboard(words_per_scene=18)


def profile_with_attempts(attempts: int) -> ProductionProfile:
    data = INITIAL_PRODUCTION_PROFILE.model_dump()
    data["maximum_correction_attempts"] = attempts
    return ProductionProfile.model_validate(data)


def test_initial_storyboard_passes_without_revision() -> None:
    calls: list[object] = []

    def revision(request: object) -> object:
        calls.append(request)
        return make_storyboard()

    result = run_bounded_correction(valid_input(), make_storyboard(), revision_function=revision)

    assert result.accepted is True
    assert result.correction_attempts_used == 0
    assert result.termination_reason == "accepted_initial_storyboard"
    assert len(result.attempts) == 1
    assert result.attempts[0].attempt_number == 0
    assert result.attempts[0].production_validation is not None
    assert calls == []


def test_failed_initial_storyboard_then_passing_first_revision() -> None:
    requests = []

    def revision(request):
        requests.append(request)
        assert request.attempt_number == 1
        assert request.source["source_id"] == "SONY-001"
        assert request.creative_brief["learning_objective"] == valid_input().creative_brief.learning_objective
        assert request.previous_storyboard["title"] == "Correction test storyboard"
        assert request.validation_feedback["passed"] is False
        return make_storyboard()

    result = run_bounded_correction(valid_input(), failing_storyboard(), revision_function=revision)

    assert result.accepted is True
    assert result.correction_attempts_used == 1
    assert result.termination_reason == "accepted_after_correction"
    assert [attempt.attempt_number for attempt in result.attempts] == [0, 1]
    assert requests[0].validation_feedback["violations"]


def test_first_revision_fails_and_second_revision_passes() -> None:
    calls = 0

    def revision(request):
        nonlocal calls
        calls += 1
        return failing_storyboard() if calls == 1 else make_storyboard()

    result = run_bounded_correction(valid_input(), failing_storyboard(), revision_function=revision)

    assert result.accepted is True
    assert calls == 2
    assert result.correction_attempts_used == 2
    assert [attempt.attempt_number for attempt in result.attempts] == [0, 1, 2]
    assert result.attempts[1].accepted is False
    assert result.attempts[2].accepted is True


def test_both_revisions_fail_and_controller_stops_after_two() -> None:
    calls = 0

    def revision(request):
        nonlocal calls
        calls += 1
        return failing_storyboard()

    result = run_bounded_correction(valid_input(), failing_storyboard(), revision_function=revision)

    assert result.accepted is False
    assert calls == 2
    assert result.correction_attempts_used == 2
    assert result.termination_reason == "maximum_correction_attempts_reached"
    assert len(result.attempts) == 3
    assert result.attempts[-1].termination_reason == "maximum_correction_attempts_reached"


def test_correction_disabled_makes_zero_revision_requests() -> None:
    calls = 0

    def revision(request):
        nonlocal calls
        calls += 1
        return make_storyboard()

    result = run_bounded_correction(
        valid_input(),
        failing_storyboard(),
        profile=profile_with_attempts(0),
        revision_function=revision,
    )

    assert result.accepted is False
    assert calls == 0
    assert result.correction_attempts_used == 0
    assert result.termination_reason == "maximum_correction_attempts_reached"
    assert len(result.attempts) == 1


def test_warnings_alone_do_not_trigger_revision() -> None:
    calls = 0

    def revision(request):
        nonlocal calls
        calls += 1
        return make_storyboard()

    result = run_bounded_correction(valid_input(), make_storyboard(), revision_function=revision)

    assert result.accepted is True
    assert result.attempts[0].production_validation is not None
    assert result.attempts[0].production_validation.warnings
    assert result.attempts[0].production_validation.violations == []
    assert calls == 0


def test_invalid_configuration_stops_without_revision() -> None:
    calls = 0

    def revision(request):
        nonlocal calls
        calls += 1
        return make_storyboard()

    invalid_profile = INITIAL_PRODUCTION_PROFILE.model_dump()
    invalid_profile["target_words_per_minute"] = "130"
    result = run_bounded_correction(
        valid_input(),
        failing_storyboard(),
        profile=invalid_profile,
        revision_function=revision,
    )

    assert result.accepted is False
    assert result.attempts == []
    assert result.correction_attempts_used == 0
    assert result.termination_reason.startswith("configuration_error:")
    assert calls == 0


def test_structurally_invalid_revision_is_rejected_and_stops() -> None:
    calls = 0
    invalid_revision = make_storyboard().model_dump()
    invalid_revision["scenes"][0]["source_quote"] = "not in source content"

    def revision(request):
        nonlocal calls
        calls += 1
        return invalid_revision

    result = run_bounded_correction(valid_input(), failing_storyboard(), revision_function=revision)

    assert result.accepted is False
    assert calls == 1
    assert result.termination_reason == "revised_structural_validation_failed"
    assert result.final_storyboard is None
    assert result.attempts[-1].structural_validation.status == "failed"
    assert result.attempts[-1].production_validation is None


def test_revision_exception_terminates_safely() -> None:
    calls = 0

    def revision(request):
        nonlocal calls
        calls += 1
        raise RuntimeError("offline simulated failure")

    result = run_bounded_correction(valid_input(), failing_storyboard(), revision_function=revision)

    assert result.accepted is False
    assert calls == 1
    assert result.termination_reason == "revision_function_exception"
    assert result.attempts[-1].structural_validation.status == "not_run"
    assert "offline simulated failure" in (result.attempts[-1].revision_error or "")


def test_original_input_and_storyboard_are_not_mutated() -> None:
    original_input = valid_input()
    initial = failing_storyboard()
    input_before = deepcopy(original_input.model_dump())
    storyboard_before = deepcopy(initial.model_dump())

    def revision(request):
        request.source["source_id"] = "MUTATED REQUEST COPY"
        request.previous_storyboard["title"] = "MUTATED REQUEST COPY"
        return make_storyboard()

    result = run_bounded_correction(original_input, initial, revision_function=revision)

    assert result.accepted is True
    assert original_input.model_dump() == input_before
    assert initial.model_dump() == storyboard_before


def test_attempt_history_is_complete_and_ordered() -> None:
    responses = iter([failing_storyboard(), make_storyboard()])

    result = run_bounded_correction(
        valid_input(),
        failing_storyboard(),
        revision_function=lambda request: next(responses),
    )

    assert [attempt.attempt_number for attempt in result.attempts] == [0, 1, 2]
    assert all(attempt.generated_storyboard is not None for attempt in result.attempts)
    assert result.attempts[0].corrective_feedback is not None
    assert result.attempts[1].accepted is False
    assert result.attempts[2].accepted is True
    assert result.attempts[2].termination_reason == "accepted_after_correction"


def test_historical_records_are_read_only_during_controller_execution() -> None:
    historical_paths = [
        PROJECT_ROOT / "evidence" / "runs" / "CREATIVE-001-20261217T130704752415Z-dcf54829" / "04_output_record.json",
        PROJECT_ROOT / "evidence" / "runs" / "CREATIVE-004-20261217T132423996769Z-44457352" / "04_output_record.json",
    ]
    before = [path.read_text(encoding="utf-8") for path in historical_paths]

    result = run_bounded_correction(valid_input(), make_storyboard(), revision_function=lambda request: make_storyboard())

    assert result.accepted is True
    assert [path.read_text(encoding="utf-8") for path in historical_paths] == before


def test_no_invalid_content_is_silently_accepted() -> None:
    invalid_revision = make_storyboard().model_dump()
    invalid_revision["scenes"][0]["shot_type"] = "unsupported_shot"

    result = run_bounded_correction(
        valid_input(),
        failing_storyboard(),
        revision_function=lambda request: invalid_revision,
    )

    assert result.accepted is False
    assert result.final_storyboard is None
    assert result.termination_reason == "revised_structural_validation_failed"


def test_result_is_json_serialisable_for_in_memory_evidence() -> None:
    result = run_bounded_correction(
        valid_input(),
        failing_storyboard(),
        revision_function=lambda request: make_storyboard(),
    )

    encoded = result.model_dump_json()
    decoded = json.loads(encoded)
    assert decoded["accepted"] is True
    assert decoded["attempts"][0]["attempt_number"] == 0
