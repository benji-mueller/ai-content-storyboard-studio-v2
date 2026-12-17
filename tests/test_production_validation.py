"""Tests for the independent V2 deterministic production validator."""

from copy import deepcopy
from decimal import Decimal

import pytest
from pydantic import ValidationError

from src.output_validation import StoryboardResponse
from src.production_validation import (
    INITIAL_PRODUCTION_PROFILE,
    ProductionConfigurationError,
    ProductionProfile,
    calculate_scene_narration_budget,
    count_narration_words,
    validate_production,
)


def make_storyboard(
    *,
    durations: list[int] | None = None,
    narrations: list[str] | None = None,
) -> StoryboardResponse:
    durations = durations or [10, 10, 10, 10, 10, 10]
    narrations = narrations or ["Learn this simple camera step now."] * len(durations)
    return StoryboardResponse.model_validate(
        {
            "status": "success",
            "title": "Beginner camera tutorial",
            "scenes": [
                {
                    "scene_number": index,
                    "scene_title": f"Scene {index}",
                    "duration_seconds": duration,
                    "shot_type": "medium_shot",
                    "visual_direction": "Show the camera.",
                    "narration": narration,
                    "on_screen_text": "Camera step",
                    "source_quote": None,
                }
                for index, (duration, narration) in enumerate(
                    zip(durations, narrations), start=1
                )
            ],
            "warnings": [],
        }
    )


def test_initial_profile_is_valid_and_configurable() -> None:
    assert INITIAL_PRODUCTION_PROFILE.required_scene_count == 6
    assert INITIAL_PRODUCTION_PROFILE.target_words_per_minute == Decimal("130")
    profile = ProductionProfile(
        required_scene_count=2,
        required_total_duration_seconds=20,
        maximum_total_narration_words=10,
        target_words_per_minute=100,
        reserved_time_fraction=0.1,
        maximum_correction_attempts=0,
    )
    assert profile.reserved_time_fraction == Decimal("0.1")


@pytest.mark.parametrize(
    "field,value",
    [
        ("required_scene_count", 0),
        ("required_total_duration_seconds", 0),
        ("maximum_total_narration_words", -1),
        ("target_words_per_minute", 0),
        ("target_words_per_minute", 301),
        ("reserved_time_fraction", -0.1),
        ("reserved_time_fraction", 1),
        ("maximum_correction_attempts", -1),
        ("maximum_correction_attempts", 11),
    ],
)
def test_invalid_profile_ranges_are_rejected(field: str, value: object) -> None:
    data = INITIAL_PRODUCTION_PROFILE.model_dump()
    data[field] = value
    with pytest.raises(ValidationError):
        ProductionProfile.model_validate(data)


@pytest.mark.parametrize(
    "field,value",
    [
        ("required_scene_count", True),
        ("required_total_duration_seconds", "60"),
        ("maximum_total_narration_words", 100.0),
        ("maximum_correction_attempts", False),
        ("target_words_per_minute", "130"),
        ("target_words_per_minute", float("nan")),
        ("target_words_per_minute", float("inf")),
        ("reserved_time_fraction", "0.2"),
        ("reserved_time_fraction", Decimal("NaN")),
        ("reserved_time_fraction", float("inf")),
    ],
)
def test_invalid_profile_types_are_rejected(field: str, value: object) -> None:
    data = INITIAL_PRODUCTION_PROFILE.model_dump()
    data[field] = value
    with pytest.raises(ValidationError):
        ProductionProfile.model_validate(data)


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("", 0),
        ("You'll learn camera basics.", 4),
        ("You’ll learn twenty-first-century basics.", 4),
        ("Use 2.8 at 4K with A7R.", 6),
        ("Hello, world! Focus—then capture.", 5),
        ("one\n two\tthree", 3),
    ],
)
def test_word_counting_convention(text: str, expected: int) -> None:
    assert count_narration_words(text) == expected


def test_word_counter_requires_text() -> None:
    with pytest.raises(TypeError):
        count_narration_words(None)  # type: ignore[arg-type]


@pytest.mark.parametrize(
    ("duration", "reserved", "wpm", "expected"),
    [
        (10, Decimal("0.20"), Decimal("130"), 17),
        (1, Decimal("0"), Decimal("60"), 1),
        (1, Decimal("0.01"), Decimal("59.9"), 0),
        (5, Decimal("0.125"), Decimal("120"), 8),
    ],
)
def test_scene_budget_uses_decimal_floor(
    duration: int, reserved: Decimal, wpm: Decimal, expected: int
) -> None:
    profile = ProductionProfile(
        required_scene_count=1,
        required_total_duration_seconds=duration,
        maximum_total_narration_words=100,
        target_words_per_minute=wpm,
        reserved_time_fraction=reserved,
        maximum_correction_attempts=0,
    )
    assert calculate_scene_narration_budget(duration, profile) == expected


def test_exact_limits_are_accepted_and_warning_is_non_blocking() -> None:
    profile = ProductionProfile(
        required_scene_count=6,
        required_total_duration_seconds=60,
        maximum_total_narration_words=100,
        target_words_per_minute=130,
        reserved_time_fraction=0.2,
        maximum_correction_attempts=2,
    )
    narrations = ["one two three four five six seven eight nine ten"] * 6
    result = validate_production(
        make_storyboard(narrations=narrations),
        profile,
        creative_brief_duration_seconds=60,
    )
    assert result.passed is True
    assert result.violations == []
    assert [warning.rule_id for warning in result.warnings] == ["PROD-ESTIMATE-001"]


def test_one_word_over_total_limit_is_rejected() -> None:
    seventeen_words = "one two three four five six seven eight nine ten eleven twelve thirteen fourteen fifteen sixteen seventeen"
    sixteen_words = "one two three four five six seven eight nine ten eleven twelve thirteen fourteen fifteen sixteen"
    narrations = [seventeen_words] * 5
    narrations.append(sixteen_words)
    result = validate_production(make_storyboard(narrations=narrations), creative_brief_duration_seconds=60)
    assert result.passed is False
    assert {issue.rule_id for issue in result.violations} == {"PROD-NARRATION-TOTAL-001"}


def test_one_word_over_scene_budget_is_rejected() -> None:
    narrations = ["one two three four five six seven eight nine ten"] * 5
    narrations.append("one two three four five six seven eight nine ten eleven twelve thirteen fourteen fifteen sixteen seventeen eighteen")
    result = validate_production(make_storyboard(narrations=narrations), creative_brief_duration_seconds=60)
    assert result.passed is False
    scene_issues = [issue for issue in result.violations if issue.rule_id == "PROD-NARRATION-SCENE-001"]
    assert [(issue.scene_number, issue.actual["word_count"], issue.expected["maximum_words"]) for issue in scene_issues] == [(6, 18, 17)]


def test_incorrect_scene_count_is_reported() -> None:
    storyboard = make_storyboard(durations=[10] * 5)
    result = validate_production(storyboard, creative_brief_duration_seconds=60)
    assert any(issue.rule_id == "PROD-SCENE-001" for issue in result.violations)


def test_incorrect_total_duration_is_reported() -> None:
    storyboard = make_storyboard(durations=[9, 10, 10, 10, 10, 10])
    result = validate_production(storyboard, creative_brief_duration_seconds=60)
    duration_issue = next(issue for issue in result.violations if issue.rule_id == "PROD-DURATION-001")
    assert duration_issue.actual == {"total_duration_seconds": 59}


def test_total_narration_violation_is_reported() -> None:
    narration = "one two three four five six seven eight nine ten eleven twelve thirteen fourteen fifteen sixteen seventeen"
    storyboard = make_storyboard(narrations=[narration] * 6)
    result = validate_production(storyboard, creative_brief_duration_seconds=60)
    assert any(issue.rule_id == "PROD-NARRATION-TOTAL-001" for issue in result.violations)


def test_multiple_simultaneous_violations_are_returned() -> None:
    storyboard = make_storyboard(
        durations=[8, 8, 8, 8, 8, 8, 8],
        narrations=["one two three four five six seven eight nine ten eleven twelve thirteen fourteen fifteen"] * 7,
    )
    result = validate_production(storyboard, creative_brief_duration_seconds=60)
    rule_ids = [issue.rule_id for issue in result.violations]
    assert "PROD-SCENE-001" in rule_ids
    assert "PROD-DURATION-001" in rule_ids
    assert "PROD-NARRATION-TOTAL-001" in rule_ids
    assert rule_ids.count("PROD-NARRATION-SCENE-001") == 7


def test_incompatible_profile_and_brief_duration_is_reported() -> None:
    result = validate_production(make_storyboard(), creative_brief_duration_seconds=30)
    issue = next(issue for issue in result.violations if issue.rule_id == "PROD-CONFIG-001")
    assert issue.scene_number is None
    assert issue.severity == "error"


def test_storyboard_response_requires_creative_brief_duration() -> None:
    with pytest.raises(ProductionConfigurationError):
        validate_production(make_storyboard())


def test_final_record_duration_is_used_when_brief_duration_is_omitted() -> None:
    storyboard = make_storyboard()
    result = validate_production(storyboard, creative_brief_duration_seconds=60)
    assert result.passed is True


def test_repeated_validation_is_deterministic() -> None:
    storyboard = make_storyboard()
    first = validate_production(storyboard, creative_brief_duration_seconds=60).model_dump()
    second = validate_production(storyboard, creative_brief_duration_seconds=60).model_dump()
    assert first == second


def test_validation_does_not_mutate_storyboard() -> None:
    storyboard = make_storyboard()
    before = deepcopy(storyboard.model_dump())
    validate_production(storyboard, creative_brief_duration_seconds=60)
    assert storyboard.model_dump() == before
