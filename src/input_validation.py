"""Load and validate storyboard input files."""

import argparse
import json
import sys
from pathlib import Path
from typing import Any

from pydantic import BaseModel, ConfigDict, Field, StrictInt, ValidationError, field_validator

from .error_formatting import format_validation_error, safe_file_label


class SourceMaterial(BaseModel):
    """Factual source material from the local source system."""

    model_config = ConfigDict(extra="forbid")

    source_id: str
    source_title: str
    source_reference: str
    source_pages: str | None = None
    source_content: str

    @field_validator("source_id", "source_title", "source_reference", "source_content")
    @classmethod
    def required_text_must_not_be_empty(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("must not be empty")
        return value


class CreativeBrief(BaseModel):
    """Assignment details for the requested educational storyboard."""

    model_config = ConfigDict(extra="forbid")

    project_id: str
    topic: str
    target_audience: str
    learning_objective: str
    content_format: str
    duration_seconds: StrictInt = Field(gt=0)
    language: str
    tone: str | None = None
    visual_style: str | None = None
    additional_instructions: str | None = None

    @field_validator(
        "project_id",
        "topic",
        "target_audience",
        "learning_objective",
        "content_format",
        "language",
    )
    @classmethod
    def required_text_must_not_be_empty(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("must not be empty")
        return value

    @field_validator("content_format")
    @classmethod
    def content_format_must_be_supported(cls, value: str) -> str:
        if value != "video_tutorial":
            raise ValueError("must be 'video_tutorial'")
        return value


class InputData(BaseModel):
    """Complete input contract for one storyboard assignment."""

    model_config = ConfigDict(extra="forbid")

    source: SourceMaterial
    creative_brief: CreativeBrief


def load_input_file(file_path: str | Path) -> InputData:
    """Load a UTF-8 JSON file and validate it against the input contract."""

    path = Path(file_path)
    with path.open("r", encoding="utf-8") as input_file:
        raw_data: Any = json.load(input_file)

    return InputData.model_validate(raw_data)


def main() -> int:
    """Validate one input file from the command line."""

    parser = argparse.ArgumentParser(description="Validate a storyboard input JSON file.")
    parser.add_argument("input_file", help="Path to the JSON input file")
    args = parser.parse_args()

    try:
        validated_input = load_input_file(args.input_file)
    except FileNotFoundError:
        print(f"Input file not found: {safe_file_label()}", file=sys.stderr)
        return 1
    except json.JSONDecodeError as error:
        print(
            f"Malformed JSON in {safe_file_label()} at line {error.lineno}, "
            f"column {error.colno}: {error.msg}",
            file=sys.stderr,
        )
        return 1
    except UnicodeDecodeError:
        print(f"Input file is not valid UTF-8: {safe_file_label()}", file=sys.stderr)
        return 1
    except ValidationError as error:
        print("Input validation failed:", file=sys.stderr)
        print(format_validation_error(error), file=sys.stderr)
        return 1
    except OSError as error:
        print(f"Could not read {safe_file_label()}: {type(error).__name__}", file=sys.stderr)
        return 1

    print(f"Input is valid: {args.input_file}")
    print(validated_input.model_dump_json(indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
