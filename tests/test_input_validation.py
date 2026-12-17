"""Tests for the Version 0.2 input contract and local JSON loader."""

import copy
import json
from pathlib import Path

import pytest
from pydantic import ValidationError

from src.input_validation import InputData, load_input_file


PROJECT_ROOT = Path(__file__).resolve().parents[1]
VALID_INPUT_PATH = PROJECT_ROOT / "examples" / "input_valid.json"
INVALID_INPUT_PATH = PROJECT_ROOT / "examples" / "input_invalid.json"


def valid_input_data() -> dict:
    """Return a fresh copy of the committed valid fixture."""

    return json.loads(VALID_INPUT_PATH.read_text(encoding="utf-8"))


def remove_field(data: dict, section: str, field: str) -> None:
    del data[section][field]


def validation_errors(data: dict) -> list[dict]:
    """Return structured Pydantic errors for invalid input data."""

    with pytest.raises(ValidationError) as error:
        InputData.model_validate(data)
    return error.value.errors()


def assert_field_error(
    errors: list[dict], location: tuple[str, ...], error_type: str
) -> None:
    matching_errors = [error for error in errors if error["loc"] == location]

    assert matching_errors, f"No validation error found at {location}"
    assert matching_errors[0]["type"] == error_type


def test_valid_example_is_accepted() -> None:
    validated = load_input_file(VALID_INPUT_PATH)

    assert isinstance(validated, InputData)
    assert validated.creative_brief.duration_seconds == 60
    assert validated.creative_brief.content_format == "video_tutorial"


def test_existing_invalid_example_is_rejected() -> None:
    with pytest.raises(ValidationError) as error:
        load_input_file(INVALID_INPUT_PATH)

    errors = error.value.errors()
    assert_field_error(errors, ("source", "source_content"), "missing")
    assert_field_error(errors, ("creative_brief", "target_audience"), "missing")
    assert_field_error(errors, ("creative_brief", "duration_seconds"), "int_type")


@pytest.mark.parametrize(
    "field",
    ["source_id", "source_title", "source_reference", "source_content"],
)
def test_missing_required_source_field_is_rejected(field: str) -> None:
    data = valid_input_data()
    remove_field(data, "source", field)

    errors = validation_errors(data)
    assert_field_error(errors, ("source", field), "missing")


@pytest.mark.parametrize(
    "field",
    [
        "project_id",
        "topic",
        "target_audience",
        "learning_objective",
        "content_format",
        "duration_seconds",
        "language",
    ],
)
def test_missing_required_creative_brief_field_is_rejected(field: str) -> None:
    data = valid_input_data()
    remove_field(data, "creative_brief", field)

    errors = validation_errors(data)
    assert_field_error(errors, ("creative_brief", field), "missing")


@pytest.mark.parametrize("field", ["source", "creative_brief"])
def test_missing_top_level_object_is_rejected(field: str) -> None:
    data = valid_input_data()
    del data[field]

    errors = validation_errors(data)
    assert_field_error(errors, (field,), "missing")


@pytest.mark.parametrize(
    ("section", "field", "value"),
    [
        ("source", "source_id", 123),
        ("source", "source_title", False),
        ("source", "source_reference", ["reference"]),
        ("source", "source_content", {"content": "text"}),
        ("source", "source_pages", 30),
        ("creative_brief", "project_id", 123),
        ("creative_brief", "topic", False),
        ("creative_brief", "target_audience", ["beginners"]),
        ("creative_brief", "learning_objective", {"objective": "learn"}),
        ("creative_brief", "content_format", 123),
        ("creative_brief", "language", 7),
        ("creative_brief", "tone", 5),
        ("creative_brief", "visual_style", False),
        ("creative_brief", "additional_instructions", ["instruction"]),
    ],
)
def test_incorrect_field_type_is_rejected(
    section: str, field: str, value: object
) -> None:
    data = valid_input_data()
    data[section][field] = value

    errors = validation_errors(data)
    assert_field_error(errors, (section, field), "string_type")


@pytest.mark.parametrize("duration", ["60", "one minute", 60.0, 60.5, True, False])
def test_string_float_and_boolean_durations_are_rejected(duration: object) -> None:
    data = valid_input_data()
    data["creative_brief"]["duration_seconds"] = duration

    errors = validation_errors(data)
    assert_field_error(errors, ("creative_brief", "duration_seconds"), "int_type")


@pytest.mark.parametrize("duration", [0, -1, -60])
def test_zero_and_negative_durations_are_rejected(duration: int) -> None:
    data = valid_input_data()
    data["creative_brief"]["duration_seconds"] = duration

    errors = validation_errors(data)
    assert_field_error(errors, ("creative_brief", "duration_seconds"), "greater_than")


@pytest.mark.parametrize("duration", [1, 2, 60, 3600])
def test_other_positive_integer_durations_are_accepted(duration: int) -> None:
    data = valid_input_data()
    data["creative_brief"]["duration_seconds"] = duration

    validated = InputData.model_validate(data)

    assert validated.creative_brief.duration_seconds == duration


@pytest.mark.parametrize(
    ("section", "field"),
    [
        ("source", "source_id"),
        ("source", "source_title"),
        ("source", "source_reference"),
        ("source", "source_content"),
        ("creative_brief", "project_id"),
        ("creative_brief", "topic"),
        ("creative_brief", "target_audience"),
        ("creative_brief", "learning_objective"),
        ("creative_brief", "content_format"),
        ("creative_brief", "language"),
    ],
)
@pytest.mark.parametrize("empty_value", ["", "   ", "\t\n"])
def test_empty_required_strings_are_rejected(
    section: str, field: str, empty_value: str
) -> None:
    data = valid_input_data()
    data[section][field] = empty_value

    errors = validation_errors(data)
    assert_field_error(errors, (section, field), "value_error")


@pytest.mark.parametrize(
    ("section", "field"),
    [
        ("source", "source_id"),
        ("source", "source_title"),
        ("source", "source_reference"),
        ("source", "source_content"),
        ("creative_brief", "project_id"),
        ("creative_brief", "topic"),
        ("creative_brief", "target_audience"),
        ("creative_brief", "learning_objective"),
        ("creative_brief", "content_format"),
        ("creative_brief", "duration_seconds"),
        ("creative_brief", "language"),
    ],
)
def test_explicit_null_required_fields_are_rejected(section: str, field: str) -> None:
    data = valid_input_data()
    data[section][field] = None

    errors = validation_errors(data)
    expected_type = "int_type" if field == "duration_seconds" else "string_type"
    assert_field_error(errors, (section, field), expected_type)


def test_optional_fields_may_be_omitted() -> None:
    data = valid_input_data()
    data["source"].pop("source_pages")
    data["creative_brief"].pop("tone")
    data["creative_brief"].pop("visual_style")
    data["creative_brief"].pop("additional_instructions", None)

    validated = InputData.model_validate(data)

    assert validated.source.source_pages is None
    assert validated.creative_brief.tone is None
    assert validated.creative_brief.visual_style is None
    assert validated.creative_brief.additional_instructions is None


@pytest.mark.parametrize("object_name", ["source", "creative_brief"])
@pytest.mark.parametrize("invalid_object", [[], "not an object", 123, False])
def test_source_and_creative_brief_objects_require_object_values(
    object_name: str, invalid_object: object
) -> None:
    data = valid_input_data()
    data[object_name] = invalid_object

    errors = validation_errors(data)
    assert_field_error(errors, (object_name,), "model_type")


@pytest.mark.parametrize("content_format", ["article", "video", "", "VIDEO_TUTORIAL"])
def test_unsupported_content_format_is_rejected(content_format: str) -> None:
    data = valid_input_data()
    data["creative_brief"]["content_format"] = content_format

    errors = validation_errors(data)
    assert_field_error(errors, ("creative_brief", "content_format"), "value_error")


@pytest.mark.parametrize(
    ("section", "field"),
    [
        ("source", "unexpected_source_field"),
        ("creative_brief", "unexpected_brief_field"),
    ],
)
def test_unexpected_nested_fields_are_rejected(section: str, field: str) -> None:
    data = valid_input_data()
    data[section][field] = "not permitted"

    errors = validation_errors(data)
    assert_field_error(errors, (section, field), "extra_forbidden")


def test_unexpected_top_level_field_is_rejected() -> None:
    data = valid_input_data()
    data["unexpected"] = "not permitted"

    errors = validation_errors(data)
    assert_field_error(errors, ("unexpected",), "extra_forbidden")


def test_missing_input_file_is_reported(tmp_path: Path) -> None:
    missing_path = tmp_path / "missing.json"

    with pytest.raises(FileNotFoundError):
        load_input_file(missing_path)


def test_malformed_json_file_is_reported(tmp_path: Path) -> None:
    malformed_path = tmp_path / "malformed.json"
    malformed_path.write_text('{"source": ', encoding="utf-8")

    with pytest.raises(json.JSONDecodeError):
        load_input_file(malformed_path)


def test_invalid_utf8_file_is_reported(tmp_path: Path) -> None:
    invalid_utf8_path = tmp_path / "invalid_utf8.json"
    invalid_utf8_path.write_bytes(b'{"source": "\xff"}')

    with pytest.raises(UnicodeDecodeError):
        load_input_file(invalid_utf8_path)


def test_input_validation_does_not_mutate_original_dictionary() -> None:
    data = valid_input_data()
    original_data = copy.deepcopy(data)

    InputData.model_validate(data)

    assert data == original_data


def test_original_values_are_preserved_without_transformations() -> None:
    data = valid_input_data()
    data["source"]["source_title"] = "  A title with surrounding spaces  "
    data["source"]["source_content"] = "  Exact source text.  "
    data["creative_brief"]["topic"] = "A topic with punctuation: step 1"
    original_data = copy.deepcopy(data)

    validated = InputData.model_validate(data)

    assert validated.source.source_title == original_data["source"]["source_title"]
    assert validated.source.source_content == original_data["source"]["source_content"]
    assert validated.creative_brief.topic == original_data["creative_brief"]["topic"]
    assert validated.creative_brief.duration_seconds == 60
