"""Validate LLM storyboard responses and build final output records."""

import argparse
import json
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Literal

from pydantic import (
    AwareDatetime,
    BaseModel,
    ConfigDict,
    Field,
    StrictInt,
    StrictStr,
    ValidationError,
    field_validator,
    model_validator,
)

from .input_validation import InputData, load_input_file
from .error_formatting import format_validation_error, safe_file_label


Status = Literal["success", "insufficient_information"]
ShotType = Literal[
    "wide_shot",
    "medium_shot",
    "close_up",
    "extreme_close_up",
    "over_the_shoulder",
    "screen_recording",
    "graphic",
]


class OutputValidationError(ValueError):
    """Raised when a response cannot be used in the storyboard workflow."""


class Scene(BaseModel):
    """One storyboard scene returned by the LLM."""

    model_config = ConfigDict(extra="forbid")

    scene_number: StrictInt = Field(gt=0)
    scene_title: StrictStr
    duration_seconds: StrictInt = Field(gt=0)
    shot_type: ShotType
    visual_direction: StrictStr
    narration: StrictStr
    on_screen_text: StrictStr
    source_quote: StrictStr | None

    @field_validator("source_quote")
    @classmethod
    def source_quote_must_not_be_empty(cls, value: str | None) -> str | None:
        if value is not None and not value.strip():
            raise ValueError("source_quote must be a non-empty string or null")
        return value


class StoryboardResponse(BaseModel):
    """The structured response expected from the LLM."""

    model_config = ConfigDict(extra="forbid")

    status: Status
    title: StrictStr | None
    scenes: list[Scene]
    warnings: list[StrictStr]

    @model_validator(mode="after")
    def validate_response_structure(self) -> "StoryboardResponse":
        if self.status == "success":
            if self.title is None or not self.title.strip():
                raise ValueError("success responses require a non-empty title")
            if not self.scenes:
                raise ValueError("success responses require at least one scene")
        else:
            if self.title is not None:
                raise ValueError("insufficient_information responses require title to be null")
            if self.scenes:
                raise ValueError("insufficient_information responses require an empty scenes array")
            if not self.warnings or any(not warning.strip() for warning in self.warnings):
                raise ValueError(
                    "insufficient_information responses require at least one warning"
                )

        expected_scene_number = 1
        for scene in self.scenes:
            if scene.scene_number != expected_scene_number:
                raise ValueError("scene numbers must be sequential and start at 1")
            expected_scene_number += 1
        return self


class FinalOutputRecord(BaseModel):
    """Validated internal record prepared for the Notion destination."""

    model_config = ConfigDict(extra="forbid")

    project_id: StrictStr
    source_id: StrictStr
    source_title: StrictStr
    source_reference: StrictStr
    source_pages: StrictStr | None = None
    title: StrictStr
    target_audience: StrictStr
    learning_objective: StrictStr
    content_format: Literal["video_tutorial"]
    language: StrictStr
    duration_seconds: StrictInt = Field(gt=0)
    scenes: list[Scene]
    warnings: list[StrictStr]
    status: Literal["draft"]
    created_at: AwareDatetime

    @model_validator(mode="after")
    def validate_final_record(self) -> "FinalOutputRecord":
        if not self.scenes:
            raise ValueError("final output records require at least one scene")
        total_duration = sum(scene.duration_seconds for scene in self.scenes)
        if total_duration != self.duration_seconds:
            raise ValueError("scene durations must equal duration_seconds")
        expected_scene_number = 1
        for scene in self.scenes:
            if scene.scene_number != expected_scene_number:
                raise ValueError("final output scene numbers must be sequential and start at 1")
            expected_scene_number += 1
        if self.created_at.utcoffset() != timezone.utc.utcoffset(self.created_at):
            raise ValueError("created_at must use UTC")
        return self


def _validate_source_quotes(response: StoryboardResponse, source_content: str) -> None:
    """Ensure every provided quote is an exact substring of the source content."""

    for scene in response.scenes:
        if scene.source_quote is not None and scene.source_quote not in source_content:
            raise OutputValidationError(
                f"source_quote for scene {scene.scene_number} is not an exact substring "
                f"of source_content: {scene.source_quote!r}"
            )


def validate_llm_response(
    response_data: Any,
    original_input: InputData,
) -> StoryboardResponse:
    """Validate an LLM response against the response and original input contracts."""

    try:
        response = StoryboardResponse.model_validate(response_data)
    except ValidationError as error:
        raise OutputValidationError(
            f"LLM response validation failed:\n{format_validation_error(error)}"
        ) from error

    if response.status == "success":
        requested_duration = original_input.creative_brief.duration_seconds
        actual_duration = sum(scene.duration_seconds for scene in response.scenes)
        if actual_duration != requested_duration:
            raise OutputValidationError(
                "scene durations do not match the requested duration: "
                f"expected {requested_duration}, got {actual_duration}"
            )
        _validate_source_quotes(response, original_input.source.source_content)

    return response


def build_final_output(
    response: StoryboardResponse,
    original_input: InputData,
) -> FinalOutputRecord:
    """Combine a validated successful response with the original input metadata."""

    if response.status != "success":
        raise OutputValidationError(
            "insufficient_information responses cannot be delivered to Notion"
        )

    validated_response = validate_llm_response(response.model_dump(), original_input)
    brief = original_input.creative_brief
    source = original_input.source

    record_data = {
        "project_id": brief.project_id,
        "source_id": source.source_id,
        "source_title": source.source_title,
        "source_reference": source.source_reference,
        "source_pages": source.source_pages,
        "title": validated_response.title,
        "target_audience": brief.target_audience,
        "learning_objective": brief.learning_objective,
        "content_format": brief.content_format,
        "language": brief.language,
        "duration_seconds": brief.duration_seconds,
        "scenes": [scene.model_dump() for scene in validated_response.scenes],
        "warnings": validated_response.warnings,
        "status": "draft",
        "created_at": datetime.now(timezone.utc),
    }

    try:
        return FinalOutputRecord.model_validate(record_data)
    except ValidationError as error:
        raise OutputValidationError(
            f"Final output validation failed:\n{format_validation_error(error)}"
        ) from error


def _load_json_file(file_path: str | Path) -> Any:
    path = Path(file_path)
    try:
        with path.open("r", encoding="utf-8") as input_file:
            return json.load(input_file)
    except FileNotFoundError as error:
        raise OutputValidationError(f"JSON file not found: {safe_file_label()}") from error
    except json.JSONDecodeError as error:
        raise OutputValidationError(
            f"Malformed JSON in {safe_file_label()}: {error.msg}"
        ) from error
    except UnicodeDecodeError as error:
        raise OutputValidationError("Invalid UTF-8 in local input file") from error
    except OSError as error:
        raise OutputValidationError(
            f"Could not read {safe_file_label()}: {type(error).__name__}"
        ) from error


def main() -> int:
    """Validate the example LLM response against the example input."""

    parser = argparse.ArgumentParser(
        description="Validate an LLM storyboard response against a validated input file."
    )
    parser.add_argument("llm_response", help="Path to the LLM response JSON file")
    parser.add_argument("input_file", help="Path to the original input JSON file")
    args = parser.parse_args()

    try:
        original_input = load_input_file(args.input_file)
        response_data = _load_json_file(args.llm_response)
        response = validate_llm_response(response_data, original_input)
        final_record = build_final_output(response, original_input)
    except FileNotFoundError:
        print(f"Input file not found: {safe_file_label()}", file=sys.stderr)
        return 1
    except json.JSONDecodeError as error:
        print(f"Malformed JSON in {safe_file_label()}: {error.msg}", file=sys.stderr)
        return 1
    except UnicodeDecodeError:
        print(f"Input file is not valid UTF-8: {safe_file_label()}", file=sys.stderr)
        return 1
    except OSError as error:
        print(f"Could not read {safe_file_label()}: {type(error).__name__}", file=sys.stderr)
        return 1
    except (OutputValidationError, ValidationError) as error:
        if isinstance(error, ValidationError):
            detail = format_validation_error(error)
        else:
            detail = str(error)
        print(f"Validation failed:\n{detail}", file=sys.stderr)
        return 1

    print("LLM response and final output record are valid.")
    print(final_record.model_dump_json(indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
