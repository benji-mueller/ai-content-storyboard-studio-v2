"""Tests for the Version 0.2 storyboard and final-output contracts."""

import copy
import json
import sys
from datetime import timezone
from pathlib import Path

import pytest
from pydantic import ValidationError

from src import output_validation
from src.input_validation import load_input_file
from src.output_validation import (
    FinalOutputRecord,
    OutputValidationError,
    Scene,
    StoryboardResponse,
    build_final_output,
    validate_llm_response,
)


PROJECT_ROOT = Path(__file__).resolve().parents[1]
INPUT_PATH = PROJECT_ROOT / "examples" / "input_valid.json"
LLM_RESPONSE_PATH = PROJECT_ROOT / "examples" / "llm_response.json"
OUTPUT_RECORD_PATH = PROJECT_ROOT / "examples" / "output_record.json"


def valid_input():
    return load_input_file(INPUT_PATH)


def valid_response_data() -> dict:
    return json.loads(LLM_RESPONSE_PATH.read_text(encoding="utf-8"))


def valid_output_record_data() -> dict:
    return json.loads(OUTPUT_RECORD_PATH.read_text(encoding="utf-8"))


def validation_errors(model: type, data: object) -> list[dict]:
    with pytest.raises(ValidationError) as error:
        model.model_validate(data)
    return error.value.errors()


def assert_field_error(
    errors: list[dict], location: tuple[object, ...], error_type: str
) -> None:
    matching_errors = [error for error in errors if error["loc"] == location]

    assert matching_errors, f"No validation error found at {location}"
    assert matching_errors[0]["type"] == error_type


def assert_contextual_rejection(response_data: dict) -> None:
    with pytest.raises(OutputValidationError):
        validate_llm_response(response_data, valid_input())


def test_valid_storyboard_fixture_is_accepted() -> None:
    response = validate_llm_response(valid_response_data(), valid_input())

    assert isinstance(response, StoryboardResponse)
    assert response.status == "success"
    assert len(response.scenes) == 5


@pytest.mark.parametrize("field", ["status", "title", "scenes", "warnings"])
def test_missing_required_response_field_is_rejected(field: str) -> None:
    data = valid_response_data()
    del data[field]

    errors = validation_errors(StoryboardResponse, data)
    assert_field_error(errors, (field,), "missing")


@pytest.mark.parametrize(
    "field",
    [
        "scene_number",
        "scene_title",
        "duration_seconds",
        "shot_type",
        "visual_direction",
        "narration",
        "on_screen_text",
        "source_quote",
    ],
)
def test_missing_required_scene_field_is_rejected(field: str) -> None:
    data = valid_response_data()
    del data["scenes"][0][field]

    errors = validation_errors(StoryboardResponse, data)
    assert_field_error(errors, ("scenes", 0, field), "missing")


@pytest.mark.parametrize(
    ("field", "value", "error_type", "location"),
    [
        ("status", 1, "literal_error", ("status",)),
        ("title", 123, "string_type", ("title",)),
        ("scenes", {}, "list_type", ("scenes",)),
        ("warnings", [123], "string_type", ("warnings", 0)),
        ("scene_number", "1", "int_type", ("scenes", 0, "scene_number")),
        ("scene_title", 123, "string_type", ("scenes", 0, "scene_title")),
        (
            "visual_direction",
            123,
            "string_type",
            ("scenes", 0, "visual_direction"),
        ),
        ("narration", 123, "string_type", ("scenes", 0, "narration")),
        (
            "on_screen_text",
            123,
            "string_type",
            ("scenes", 0, "on_screen_text"),
        ),
        (
            "duration_seconds",
            8.0,
            "int_type",
            ("scenes", 0, "duration_seconds"),
        ),
        (
            "shot_type",
            "unsupported_shot",
            "literal_error",
            ("scenes", 0, "shot_type"),
        ),
        (
            "source_quote",
            123,
            "string_type",
            ("scenes", 0, "source_quote"),
        ),
    ],
)
def test_incorrect_response_and_scene_types_are_rejected(
    field: str, value: object, error_type: str, location: tuple[object, ...]
) -> None:
    data = valid_response_data()
    if field in {"status", "title", "scenes", "warnings"}:
        data[field] = value
    else:
        data["scenes"][0][field] = value

    errors = validation_errors(StoryboardResponse, data)
    assert_field_error(errors, location, error_type)


def test_unexpected_response_field_is_rejected() -> None:
    data = valid_response_data()
    data["unexpected"] = "not permitted"

    errors = validation_errors(StoryboardResponse, data)
    assert_field_error(errors, ("unexpected",), "extra_forbidden")


def test_unexpected_scene_field_is_rejected() -> None:
    data = valid_response_data()
    data["scenes"][0]["unexpected"] = "not permitted"

    errors = validation_errors(StoryboardResponse, data)
    assert_field_error(errors, ("scenes", 0, "unexpected"), "extra_forbidden")


@pytest.mark.parametrize("status", ["draft", "approved", "failure", ""])
def test_unsupported_response_status_is_rejected(status: str) -> None:
    data = valid_response_data()
    data["status"] = status

    errors = validation_errors(StoryboardResponse, data)
    assert_field_error(errors, ("status",), "literal_error")


@pytest.mark.parametrize("shot_type", ["pan", "tracking", "unknown", ""])
def test_unsupported_shot_type_is_rejected(shot_type: str) -> None:
    data = valid_response_data()
    data["scenes"][0]["shot_type"] = shot_type

    errors = validation_errors(StoryboardResponse, data)
    assert_field_error(errors, ("scenes", 0, "shot_type"), "literal_error")


@pytest.mark.parametrize("field", ["scene_number", "duration_seconds"])
@pytest.mark.parametrize("value", ["1", 1.0, True, False])
def test_scene_numbers_and_durations_require_strict_integers(
    field: str, value: object
) -> None:
    data = valid_response_data()
    data["scenes"][0][field] = value

    errors = validation_errors(StoryboardResponse, data)
    assert_field_error(errors, ("scenes", 0, field), "int_type")


@pytest.mark.parametrize("field", ["scene_number", "duration_seconds"])
@pytest.mark.parametrize("value", [0, -1])
def test_scene_numbers_and_durations_must_be_positive(
    field: str, value: int
) -> None:
    data = valid_response_data()
    data["scenes"][0][field] = value

    errors = validation_errors(StoryboardResponse, data)
    assert_field_error(errors, ("scenes", 0, field), "greater_than")


def test_source_quote_is_required_but_nullable() -> None:
    data = valid_response_data()
    del data["scenes"][0]["source_quote"]
    missing_errors = validation_errors(StoryboardResponse, data)
    assert_field_error(missing_errors, ("scenes", 0, "source_quote"), "missing")

    data = valid_response_data()
    data["scenes"][1]["source_quote"] = None
    response = StoryboardResponse.model_validate(data)

    assert response.scenes[1].source_quote is None


def test_success_requires_title_and_at_least_one_scene() -> None:
    no_title = valid_response_data()
    no_title["title"] = None
    assert any(error["type"] == "value_error" for error in validation_errors(StoryboardResponse, no_title))

    empty_title = valid_response_data()
    empty_title["title"] = "   "
    assert any(error["type"] == "value_error" for error in validation_errors(StoryboardResponse, empty_title))

    no_scenes = valid_response_data()
    no_scenes["scenes"] = []
    assert any(error["type"] == "value_error" for error in validation_errors(StoryboardResponse, no_scenes))


def test_correct_total_duration_is_accepted() -> None:
    response = validate_llm_response(valid_response_data(), valid_input())

    assert sum(scene.duration_seconds for scene in response.scenes) == 60


@pytest.mark.parametrize("change", [-1, 1])
def test_total_duration_shorter_or_longer_than_requested_is_rejected(change: int) -> None:
    data = valid_response_data()
    data["scenes"][-1]["duration_seconds"] += change

    assert_contextual_rejection(data)


def test_consecutive_scene_numbering_is_accepted() -> None:
    response = StoryboardResponse.model_validate(valid_response_data())

    assert [scene.scene_number for scene in response.scenes] == [1, 2, 3, 4, 5]


@pytest.mark.parametrize(
    "scene_numbers",
    [
        [1, 1, 3, 4, 5],
        [1, 2, 4, 5, 6],
        [5, 4, 3, 2, 1],
        [2, 3, 4, 5, 6],
    ],
)
def test_duplicate_skipped_reversed_or_wrong_starting_numbers_are_rejected(
    scene_numbers: list[int],
) -> None:
    data = valid_response_data()
    for scene, scene_number in zip(data["scenes"], scene_numbers):
        scene["scene_number"] = scene_number

    errors = validation_errors(StoryboardResponse, data)
    assert any(error["type"] == "value_error" for error in errors)


def test_exact_source_quotes_are_accepted() -> None:
    response = validate_llm_response(valid_response_data(), valid_input())

    assert response.scenes[1].source_quote in valid_input().source.source_content


@pytest.mark.parametrize(
    "quote_change",
    [
        "This sentence was fabricated.",
        "select Intelligent Auto mode using the mode dial and its lock release button.",
        "Select Intelligent Auto, mode using the mode dial and its lock release button.",
    ],
)
def test_fabricated_case_or_punctuation_changed_quotes_are_rejected(
    quote_change: str,
) -> None:
    data = valid_response_data()
    data["scenes"][1]["source_quote"] = quote_change

    assert_contextual_rejection(data)


@pytest.mark.parametrize("quote", ["", "   ", "\t\n"])
def test_empty_or_whitespace_source_quotes_are_rejected(quote: str) -> None:
    data = valid_response_data()
    data["scenes"][1]["source_quote"] = quote

    errors = validation_errors(StoryboardResponse, data)
    assert_field_error(errors, ("scenes", 1, "source_quote"), "value_error")


def test_null_quote_is_accepted_for_a_purely_creative_scene_shape() -> None:
    data = valid_response_data()
    data["scenes"][0]["source_quote"] = None

    response = validate_llm_response(data, valid_input())

    assert response.scenes[0].source_quote is None


def test_null_quote_limitation_no_factual_scene_classifier() -> None:
    """The current implementation cannot classify factual scenes semantically."""

    data = valid_response_data()
    for scene in data["scenes"]:
        scene["source_quote"] = None

    response = validate_llm_response(data, valid_input())

    # This demonstrates the current schema limitation, not full semantic compliance.
    assert all(scene.source_quote is None for scene in response.scenes)


@pytest.mark.parametrize("field", ["visual_direction", "narration", "on_screen_text"])
def test_empty_scene_content_is_allowed_by_the_current_contract(field: str) -> None:
    data = valid_response_data()
    data["scenes"][0][field] = ""

    response = StoryboardResponse.model_validate(data)

    assert getattr(response.scenes[0], field) == ""


def test_valid_insufficient_information_response_is_accepted() -> None:
    response = StoryboardResponse.model_validate(
        {
            "status": "insufficient_information",
            "title": None,
            "scenes": [],
            "warnings": ["The source does not contain enough information."],
        }
    )

    assert response.status == "insufficient_information"


@pytest.mark.parametrize(
    "change",
    [
        {"title": "A title"},
        {"scenes": [valid_response_data()["scenes"][0]]},
        {"warnings": []},
        {"warnings": [""]},
    ],
)
def test_insufficient_information_with_invalid_structure_is_rejected(
    change: dict,
) -> None:
    data = {
        "status": "insufficient_information",
        "title": None,
        "scenes": [],
        "warnings": ["The source is insufficient."],
    }
    data.update(change)

    errors = validation_errors(StoryboardResponse, data)
    assert any(error["type"] == "value_error" for error in errors)


def test_insufficient_information_cannot_build_final_output() -> None:
    response = StoryboardResponse.model_validate(
        {
            "status": "insufficient_information",
            "title": None,
            "scenes": [],
            "warnings": ["The source is insufficient."],
        }
    )

    with pytest.raises(OutputValidationError):
        build_final_output(response, valid_input())


def test_successful_final_output_record_is_constructed() -> None:
    record = build_final_output(
        validate_llm_response(valid_response_data(), valid_input()), valid_input()
    )

    assert isinstance(record, FinalOutputRecord)
    assert record.status == "draft"
    assert record.created_at.tzinfo is not None
    assert record.created_at.utcoffset() == timezone.utc.utcoffset(record.created_at)


def test_existing_output_fixture_is_a_valid_final_record() -> None:
    record = FinalOutputRecord.model_validate(valid_output_record_data())

    assert record.status == "draft"
    assert record.duration_seconds == 60


def test_final_output_preserves_original_metadata_and_response_content() -> None:
    original_input = valid_input()
    response_data = valid_response_data()
    response = validate_llm_response(response_data, original_input)
    record = build_final_output(response, original_input)

    assert record.project_id == original_input.creative_brief.project_id
    assert record.source_id == original_input.source.source_id
    assert record.source_title == original_input.source.source_title
    assert record.source_reference == original_input.source.source_reference
    assert record.source_pages == original_input.source.source_pages
    assert record.title == response.title
    assert record.learning_objective == original_input.creative_brief.learning_objective
    assert record.target_audience == original_input.creative_brief.target_audience
    assert record.language == original_input.creative_brief.language
    assert record.content_format == original_input.creative_brief.content_format
    assert record.duration_seconds == original_input.creative_brief.duration_seconds
    assert [scene.model_dump() for scene in record.scenes] == [
        scene.model_dump() for scene in response.scenes
    ]
    assert record.warnings == response.warnings


def test_final_output_preserves_nonempty_warnings() -> None:
    original_input = valid_input()
    response_data = valid_response_data()
    response_data["warnings"] = ["Narration timing requires human review."]
    response = validate_llm_response(response_data, original_input)

    record = build_final_output(response, original_input)

    assert record.warnings == ["Narration timing requires human review."]


@pytest.mark.parametrize(
    ("field", "value", "error_type"),
    [
        ("status", "approved", "literal_error"),
        ("duration_seconds", "60", "int_type"),
        ("duration_seconds", 0, "greater_than"),
        ("created_at", "2026-12-15T12:00:00", "timezone_aware"),
    ],
)
def test_invalid_final_output_record_is_rejected(
    field: str, value: object, error_type: str
) -> None:
    data = valid_output_record_data()
    data[field] = value

    errors = validation_errors(FinalOutputRecord, data)
    assert_field_error(errors, (field,), error_type)


def test_final_output_rejects_duration_total_mismatch() -> None:
    data = valid_output_record_data()
    data["duration_seconds"] = 59

    errors = validation_errors(FinalOutputRecord, data)
    assert any(error["type"] == "value_error" for error in errors)


@pytest.mark.parametrize(
    "scene_numbers",
    [
        [1, 1, 3, 4, 5],
        [1, 2, 4, 5, 6],
        [5, 4, 3, 2, 1],
        [2, 3, 4, 5, 6],
    ],
)
def test_final_output_requires_consecutive_scene_numbers(
    scene_numbers: list[int],
) -> None:
    data = valid_output_record_data()
    for scene, scene_number in zip(data["scenes"], scene_numbers):
        scene["scene_number"] = scene_number

    errors = validation_errors(FinalOutputRecord, data)
    assert any(error["type"] == "value_error" for error in errors)


def test_building_output_does_not_mutate_input_or_response_data() -> None:
    original_response_data = valid_response_data()
    response_before = copy.deepcopy(original_response_data)

    original_input = load_input_file(INPUT_PATH)
    response = validate_llm_response(original_response_data, original_input)
    input_before = copy.deepcopy(original_input.model_dump())
    response_before_model = copy.deepcopy(response.model_dump())
    build_final_output(response, original_input)

    assert original_response_data == response_before
    assert original_input.model_dump() == input_before
    assert response.model_dump() == response_before_model


def test_missing_llm_response_file_is_reported_by_cli(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    missing_path = tmp_path / "missing_response.json"
    monkeypatch.setattr(
        sys,
        "argv",
        ["output_validation.py", str(missing_path), str(INPUT_PATH)],
    )

    assert output_validation.main() == 1
    assert "Validation failed" in capsys.readouterr().err


def test_malformed_llm_response_file_is_reported_by_cli(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    malformed_path = tmp_path / "malformed_response.json"
    malformed_path.write_text('{"status": ', encoding="utf-8")
    monkeypatch.setattr(
        sys,
        "argv",
        ["output_validation.py", str(malformed_path), str(INPUT_PATH)],
    )

    assert output_validation.main() == 1
    assert "Validation failed" in capsys.readouterr().err


def test_invalid_utf8_llm_response_is_reported_by_cli(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    invalid_utf8_path = tmp_path / "invalid_utf8_response.json"
    invalid_utf8_path.write_bytes(b'{"status": "success", "title": "\xff"}')
    monkeypatch.setattr(
        sys,
        "argv",
        ["output_validation.py", str(invalid_utf8_path), str(INPUT_PATH)],
    )

    assert output_validation.main() == 1
    error_output = capsys.readouterr().err
    assert "Validation failed" in error_output
    assert "UTF-8" in error_output


def test_missing_original_input_file_is_reported_by_cli(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    missing_path = tmp_path / "missing_input.json"
    monkeypatch.setattr(
        sys,
        "argv",
        ["output_validation.py", str(LLM_RESPONSE_PATH), str(missing_path)],
    )

    assert output_validation.main() == 1
    error_output = capsys.readouterr().err
    assert "Input file not found" in error_output


def test_malformed_original_input_file_is_reported_by_cli(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    malformed_path = tmp_path / "malformed_input.json"
    malformed_path.write_text('{"source": ', encoding="utf-8")
    monkeypatch.setattr(
        sys,
        "argv",
        ["output_validation.py", str(LLM_RESPONSE_PATH), str(malformed_path)],
    )

    assert output_validation.main() == 1
    error_output = capsys.readouterr().err
    assert "Malformed JSON" in error_output


def test_invalid_utf8_original_input_file_is_reported_by_cli(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    invalid_utf8_path = tmp_path / "invalid_utf8_input.json"
    invalid_utf8_path.write_bytes(b'{"source": "\xff"}')
    monkeypatch.setattr(
        sys,
        "argv",
        ["output_validation.py", str(LLM_RESPONSE_PATH), str(invalid_utf8_path)],
    )

    assert output_validation.main() == 1
    error_output = capsys.readouterr().err
    assert "not valid UTF-8" in error_output
