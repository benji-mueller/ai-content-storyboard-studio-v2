"""Deterministic production checks for structurally valid storyboards.

This module is intentionally independent from the V1 workflow. It evaluates
an already validated storyboard and returns production feedback; it does not
call an API, mutate the storyboard, or implement correction retries.
"""

from __future__ import annotations

from decimal import Decimal, InvalidOperation, ROUND_FLOOR
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, StrictInt, field_validator

from .output_validation import FinalOutputRecord, Scene, StoryboardResponse


Severity = Literal["error", "warning"]
Storyboard = StoryboardResponse | FinalOutputRecord


class ProductionConfigurationError(ValueError):
    """Raised when a production profile or supplied brief duration is invalid."""


def _strict_decimal(value: Any, field_name: str) -> Decimal:
    """Convert an accepted numeric value to Decimal without coercing strings/bools."""

    if isinstance(value, bool) or not isinstance(value, (int, float, Decimal)):
        raise ValueError(f"{field_name} must be a finite number, not a coerced value")
    try:
        decimal_value = Decimal(str(value))
    except (InvalidOperation, ValueError) as error:
        raise ValueError(f"{field_name} must be a finite number") from error
    if not decimal_value.is_finite():
        raise ValueError(f"{field_name} must be finite")
    return decimal_value


class ProductionProfile(BaseModel):
    """Strict, configurable limits for one production-validation run."""

    model_config = ConfigDict(extra="forbid")

    required_scene_count: StrictInt = Field(ge=1)
    required_total_duration_seconds: StrictInt = Field(ge=1)
    maximum_total_narration_words: StrictInt = Field(ge=0)
    target_words_per_minute: Decimal
    reserved_time_fraction: Decimal
    maximum_correction_attempts: StrictInt = Field(ge=0, le=10)

    @field_validator("target_words_per_minute", mode="before")
    @classmethod
    def validate_speaking_speed(cls, value: Any) -> Decimal:
        decimal_value = _strict_decimal(value, "target_words_per_minute")
        if decimal_value <= 0 or decimal_value > 300:
            raise ValueError("target_words_per_minute must be greater than 0 and at most 300")
        return decimal_value

    @field_validator("reserved_time_fraction", mode="before")
    @classmethod
    def validate_reserved_time(cls, value: Any) -> Decimal:
        decimal_value = _strict_decimal(value, "reserved_time_fraction")
        if decimal_value < 0 or decimal_value >= 1:
            raise ValueError("reserved_time_fraction must be at least 0 and less than 1")
        return decimal_value


INITIAL_PRODUCTION_PROFILE = ProductionProfile(
    required_scene_count=6,
    required_total_duration_seconds=60,
    maximum_total_narration_words=100,
    target_words_per_minute=130,
    reserved_time_fraction=Decimal("0.20"),
    maximum_correction_attempts=2,
)

PRODUCTION_PROFILES: dict[str, ProductionProfile] = {
    "beginner_60s": INITIAL_PRODUCTION_PROFILE,
}


def resolve_production_profile(selection: str | ProductionProfile) -> tuple[str, ProductionProfile]:
    """Resolve an explicit profile selection without silently choosing one."""

    if isinstance(selection, ProductionProfile):
        return "custom", ProductionProfile.model_validate(selection)
    if not isinstance(selection, str) or not selection.strip():
        raise ProductionConfigurationError("production profile selection must be a non-empty name")
    profile = PRODUCTION_PROFILES.get(selection)
    if profile is None:
        available = ", ".join(sorted(PRODUCTION_PROFILES))
        raise ProductionConfigurationError(
            f"unknown production profile '{selection}'; available profiles: {available}"
        )
    return selection, ProductionProfile.model_validate(profile)


class ProductionValidationIssue(BaseModel):
    """One JSON-serialisable production validation result."""

    model_config = ConfigDict(extra="forbid")

    rule_id: str
    scene_number: StrictInt | None = None
    expected: dict[str, Any]
    actual: dict[str, Any]
    message: str
    corrective_feedback: str
    severity: Severity


class ProductionValidationResult(BaseModel):
    """All production errors and warnings found in one validation run."""

    model_config = ConfigDict(extra="forbid")

    passed: bool
    violations: list[ProductionValidationIssue]
    warnings: list[ProductionValidationIssue]


def count_narration_words(narration: str) -> int:
    """Count words using the approved English-first deterministic convention.

    Letters and digits form tokens. Apostrophes and hyphens remain inside a
    token only when surrounded by alphanumeric characters. A decimal point
    remains inside a numeric token only when surrounded by digits.
    """

    if not isinstance(narration, str):
        raise TypeError("narration must be a string")

    text = narration.replace("’", "'")
    count = 0
    index = 0
    while index < len(text):
        if not text[index].isalnum():
            index += 1
            continue

        count += 1
        index += 1
        while index < len(text):
            character = text[index]
            if character.isalnum():
                index += 1
                continue
            previous = text[index - 1]
            following = text[index + 1] if index + 1 < len(text) else ""
            is_internal_apostrophe_or_hyphen = (
                character in {"'", "-"}
                and previous.isalnum()
                and following.isalnum()
            )
            is_decimal_point = (
                character == "."
                and previous.isdigit()
                and following.isdigit()
            )
            if is_internal_apostrophe_or_hyphen or is_decimal_point:
                index += 1
                continue
            break

    return count


def calculate_scene_narration_budget(
    scene_duration_seconds: int,
    profile: ProductionProfile = INITIAL_PRODUCTION_PROFILE,
) -> int:
    """Calculate one scene's narration budget using Decimal floor arithmetic."""

    if isinstance(scene_duration_seconds, bool) or not isinstance(scene_duration_seconds, int):
        raise TypeError("scene_duration_seconds must be an integer")
    if scene_duration_seconds <= 0:
        raise ValueError("scene_duration_seconds must be positive")

    available_fraction = Decimal(1) - profile.reserved_time_fraction
    budget = (
        Decimal(scene_duration_seconds)
        * available_fraction
        * profile.target_words_per_minute
        / Decimal(60)
    )
    return int(budget.to_integral_value(rounding=ROUND_FLOOR))


def _issue(
    *,
    rule_id: str,
    scene_number: int | None,
    expected: dict[str, Any],
    actual: dict[str, Any],
    message: str,
    corrective_feedback: str,
    severity: Severity,
) -> ProductionValidationIssue:
    return ProductionValidationIssue(
        rule_id=rule_id,
        scene_number=scene_number,
        expected=expected,
        actual=actual,
        message=message,
        corrective_feedback=corrective_feedback,
        severity=severity,
    )


def _brief_duration(storyboard: Storyboard, supplied_duration: Any) -> int | None:
    if supplied_duration is None:
        if isinstance(storyboard, FinalOutputRecord):
            return storyboard.duration_seconds
        raise ProductionConfigurationError(
            "creative_brief_duration_seconds is required for a StoryboardResponse"
        )
    if isinstance(supplied_duration, bool) or not isinstance(supplied_duration, int):
        raise ProductionConfigurationError(
            "creative_brief_duration_seconds must be a positive integer"
        )
    if supplied_duration <= 0:
        raise ProductionConfigurationError(
            "creative_brief_duration_seconds must be a positive integer"
        )
    return supplied_duration


def validate_production(
    storyboard: Storyboard,
    profile: ProductionProfile = INITIAL_PRODUCTION_PROFILE,
    *,
    creative_brief_duration_seconds: int | None = None,
) -> ProductionValidationResult:
    """Return every applicable production violation for a validated storyboard.

    Structural validation must happen before this function. The optional
    creative-brief duration is required for a ``StoryboardResponse`` and is
    inferred from a ``FinalOutputRecord`` when available.
    """

    brief_duration = _brief_duration(storyboard, creative_brief_duration_seconds)
    violations: list[ProductionValidationIssue] = []
    warnings: list[ProductionValidationIssue] = []

    if brief_duration is not None and brief_duration != profile.required_total_duration_seconds:
        violations.append(
            _issue(
                rule_id="PROD-CONFIG-001",
                scene_number=None,
                expected={
                    "creative_brief_duration_seconds": profile.required_total_duration_seconds
                },
                actual={"creative_brief_duration_seconds": brief_duration},
                message="The production profile duration is incompatible with the creative brief.",
                corrective_feedback=(
                    "Select a profile whose total duration matches the creative brief; "
                    "do not change the creative brief implicitly."
                ),
                severity="error",
            )
        )

    scenes: list[Scene] = list(storyboard.scenes)
    actual_scene_count = len(scenes)
    if actual_scene_count != profile.required_scene_count:
        violations.append(
            _issue(
                rule_id="PROD-SCENE-001",
                scene_number=None,
                expected={"scene_count": profile.required_scene_count},
                actual={"scene_count": actual_scene_count},
                message=(
                    f"Storyboard contains {actual_scene_count} scenes; "
                    f"exactly {profile.required_scene_count} are required."
                ),
                corrective_feedback=(
                    f"Provide exactly {profile.required_scene_count} scenes while preserving "
                    "the learning objective and source-grounded content."
                ),
                severity="error",
            )
        )

    total_duration = sum(scene.duration_seconds for scene in scenes)
    if total_duration != profile.required_total_duration_seconds:
        violations.append(
            _issue(
                rule_id="PROD-DURATION-001",
                scene_number=None,
                expected={"total_duration_seconds": profile.required_total_duration_seconds},
                actual={"total_duration_seconds": total_duration},
                message=(
                    f"Scene durations total {total_duration} seconds; "
                    f"exactly {profile.required_total_duration_seconds} are required."
                ),
                corrective_feedback=(
                    "Adjust scene durations so their exact sum matches the configured total "
                    "without changing the source or learning objective."
                ),
                severity="error",
            )
        )

    scene_word_counts = [count_narration_words(scene.narration) for scene in scenes]
    total_words = sum(scene_word_counts)
    if total_words > profile.maximum_total_narration_words:
        violations.append(
            _issue(
                rule_id="PROD-NARRATION-TOTAL-001",
                scene_number=None,
                expected={"maximum_total_narration_words": profile.maximum_total_narration_words},
                actual={"total_narration_words": total_words},
                message=(
                    f"Narration contains {total_words} words; the maximum is "
                    f"{profile.maximum_total_narration_words}."
                ),
                corrective_feedback=(
                    f"Reduce total narration to {profile.maximum_total_narration_words} words "
                    "or fewer while preserving the learning objective and factual meaning."
                ),
                severity="error",
            )
        )

    for scene, word_count in zip(scenes, scene_word_counts):
        budget = calculate_scene_narration_budget(scene.duration_seconds, profile)
        if word_count > budget:
            violations.append(
                _issue(
                    rule_id="PROD-NARRATION-SCENE-001",
                    scene_number=scene.scene_number,
                    expected={"maximum_words": budget},
                    actual={
                        "word_count": word_count,
                        "duration_seconds": scene.duration_seconds,
                    },
                    message=(
                        f"Scene {scene.scene_number} contains {word_count} narration words "
                        f"but its deterministic budget is {budget}."
                    ),
                    corrective_feedback=(
                        f"Shorten scene {scene.scene_number} narration to {budget} words or "
                        "fewer while preserving the learning objective and source-grounded meaning."
                    ),
                    severity="error",
                )
            )

    warnings.append(
        _issue(
            rule_id="PROD-ESTIMATE-001",
            scene_number=None,
            expected={"duration_status": "estimated"},
            actual={
                "target_words_per_minute": str(profile.target_words_per_minute),
                "reserved_time_fraction": str(profile.reserved_time_fraction),
            },
            message=(
                "Narration timing is estimated from word count; it is not measured speech duration."
            ),
            corrective_feedback="Confirm pacing, pauses and demonstrations during human editorial review.",
            severity="warning",
        )
    )

    return ProductionValidationResult(
        passed=not violations,
        violations=violations,
        warnings=warnings,
    )
