"""Safe, structured diagnostics shared by application boundaries."""

from __future__ import annotations

from typing import Any


# These are contract field names.  Unknown user-controlled keys are represented
# generically so an unexpected key cannot become an error-message data channel.
KNOWN_FIELD_NAMES = {
    "source",
    "creative_brief",
    "source_id",
    "source_title",
    "source_reference",
    "source_pages",
    "source_content",
    "project_id",
    "topic",
    "target_audience",
    "learning_objective",
    "content_format",
    "duration_seconds",
    "language",
    "tone",
    "visual_style",
    "additional_instructions",
    "status",
    "title",
    "scenes",
    "warnings",
    "scene_number",
    "scene_title",
    "shot_type",
    "visual_direction",
    "narration",
    "on_screen_text",
    "source_quote",
    "created_at",
}


def _safe_location(location: tuple[Any, ...] | list[Any] | Any) -> str:
    if not isinstance(location, (tuple, list)):
        return "<field>"

    parts: list[str] = []
    for part in location:
        if isinstance(part, int):
            parts.append(str(part))
        elif isinstance(part, str) and part in KNOWN_FIELD_NAMES:
            parts.append(part)
        else:
            parts.append("<unexpected-field>")
    return ".".join(parts) or "<general>"


SAFE_ERROR_MESSAGES = {
    "missing": "Field required",
    "int_type": "Input should be a valid integer",
    "string_type": "Input should be a valid string",
    "bool_type": "Input should be a valid boolean",
    "list_type": "Input should be a valid list",
    "dict_type": "Input should be a valid dictionary",
    "model_type": "Input should be a valid dictionary or model instance",
    "literal_error": "Input should be one of the permitted values",
    "greater_than": "Input should be greater than the required minimum",
    "extra_forbidden": "Extra inputs are not permitted",
    "value_error": "Value failed validation",
}


def format_validation_error(error: Any) -> str:
    """Format Pydantic errors without raw input values or validation context."""

    try:
        details = error.errors(
            include_context=False,
            include_input=False,
            include_url=False,
        )
    except TypeError:
        raw_details = error.errors()
        details = [
            {
                key: value
                for key, value in detail.items()
                if key not in {"input", "ctx", "url"}
            }
            for detail in raw_details
        ]

    lines = []
    for detail in details:
        error_type = detail.get("type", "validation_error")
        location = _safe_location(detail.get("loc", ()))
        message = SAFE_ERROR_MESSAGES.get(error_type, "Validation failed")
        lines.append(f"{location}: {message} [type={error_type}]")
    return "\n".join(lines) or "Validation failed"


def safe_file_label() -> str:
    """Return a useful generic label without exposing a local filesystem path."""

    return "<local input file>"
