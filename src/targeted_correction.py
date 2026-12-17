"""Planning and safe merging for targeted narration corrections."""

from __future__ import annotations

from copy import deepcopy
from decimal import Decimal, ROUND_FLOOR
from typing import Any

from pydantic import BaseModel, ConfigDict, Field, StrictInt, StrictStr, ValidationError, field_validator

from .output_validation import StoryboardResponse
from .production_validation import (
    ProductionProfile,
    ProductionValidationResult,
    calculate_scene_narration_budget,
    count_narration_words,
)


NARRATION_RULES = {"PROD-NARRATION-TOTAL-001", "PROD-NARRATION-SCENE-001"}


class TargetedCorrectionError(ValueError):
    """Raised when targeted correction cannot safely be planned or merged."""


class TargetedReplacement(BaseModel):
    """One strict scene narration replacement returned by the LLM."""

    model_config = ConfigDict(extra="forbid")

    scene_number: StrictInt = Field(gt=0)
    narration: StrictStr

    @field_validator("narration")
    @classmethod
    def narration_must_not_be_empty(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("replacement narration must not be empty or whitespace-only")
        return value


class TargetedCorrectionResponse(BaseModel):
    """Minimal targeted response schema."""

    model_config = ConfigDict(extra="forbid")

    replacements: list[TargetedReplacement]

    @field_validator("replacements")
    @classmethod
    def replacement_scene_numbers_must_be_unique(
        cls, value: list[TargetedReplacement]
    ) -> list[TargetedReplacement]:
        numbers = [replacement.scene_number for replacement in value]
        if len(numbers) != len(set(numbers)):
            raise ValueError("replacement scene numbers must be unique")
        return value


class TargetedScenePlan(BaseModel):
    """Deterministic word targets for one selected scene."""

    model_config = ConfigDict(extra="forbid")

    scene_number: StrictInt
    current_word_count: StrictInt
    hard_word_budget: StrictInt
    conservative_target_words: StrictInt
    requested_target_words: StrictInt
    requested_reduction: StrictInt


class TargetedCorrectionPlan(BaseModel):
    """Complete deterministic plan sent to one targeted revision attempt."""

    model_config = ConfigDict(extra="forbid")

    strategy: str = "targeted_narration"
    target_scene_numbers: list[StrictInt]
    scenes: list[TargetedScenePlan]
    current_total_words: StrictInt
    hard_total_words: StrictInt
    conservative_total_target_words: StrictInt
    projected_total_words: StrictInt
    requested_total_reduction: StrictInt


def _floor_decimal(value: Decimal) -> int:
    return int(value.to_integral_value(rounding=ROUND_FLOOR))


def conservative_target_words(hard_word_budget: int) -> int:
    """Return floor(hard budget * 0.85), without changing the hard limit."""

    return _floor_decimal(Decimal(hard_word_budget) * Decimal("0.85"))


def _blocking_violation_ids(result: ProductionValidationResult) -> set[str]:
    return {issue.rule_id for issue in result.violations}


def _targetable_or_raise(result: ProductionValidationResult) -> None:
    unsupported = _blocking_violation_ids(result) - NARRATION_RULES
    if unsupported:
        raise TargetedCorrectionError(
            "targeted narration correction is not applicable to non-narration violations: "
            + ", ".join(sorted(unsupported))
        )


def build_targeted_plan(
    storyboard: StoryboardResponse,
    production_result: ProductionValidationResult,
    profile: ProductionProfile,
) -> TargetedCorrectionPlan:
    """Select scenes and allocate deterministic narration targets."""

    if production_result.passed:
        raise TargetedCorrectionError("targeted correction is unnecessary for a passing result")
    _targetable_or_raise(production_result)

    scenes = list(storyboard.scenes)
    counts = {scene.scene_number: count_narration_words(scene.narration) for scene in scenes}
    budgets = {
        scene.scene_number: calculate_scene_narration_budget(scene.duration_seconds, profile)
        for scene in scenes
    }
    conservative = {
        number: conservative_target_words(budget) for number, budget in budgets.items()
    }
    for number, count in counts.items():
        if count > 0 and budgets[number] == 0:
            raise TargetedCorrectionError(
                f"scene {number} cannot be corrected without empty narration because its hard budget is zero"
            )

    scene_violations = {
        issue.scene_number
        for issue in production_result.violations
        if issue.rule_id == "PROD-NARRATION-SCENE-001" and issue.scene_number is not None
    }
    total_violation = any(
        issue.rule_id == "PROD-NARRATION-TOTAL-001" for issue in production_result.violations
    )
    selected = set(scene_violations)
    current_total = sum(counts.values())
    hard_total = profile.maximum_total_narration_words
    conservative_total = conservative_target_words(hard_total)

    def reduction_for(number: int, target: int | None = None) -> int:
        requested = max(1, conservative[number]) if target is None else target
        return max(0, counts[number] - requested)

    if total_violation:
        ordered_candidates = sorted(
            (number for number, count in counts.items() if count > 0),
            key=lambda number: (-counts[number], number),
        )
        # Start with scenes that already fail individually, then add the
        # largest narration contributors until the conservative total target
        # is reached or every narration-bearing scene is selected.
        ordered = list(sorted(selected)) + [number for number in ordered_candidates if number not in selected]
        projected = current_total - sum(reduction_for(number) for number in selected)
        for number in ordered:
            if number in selected:
                continue
            if projected <= conservative_total:
                break
            if reduction_for(number) == 0:
                continue
            selected.add(number)
            projected -= reduction_for(number)

        if projected > conservative_total:
            selected.update(ordered_candidates)
            projected = current_total - sum(reduction_for(number) for number in selected)

        if projected > hard_total:
            # The conservative target is advisory. Lower selected targets,
            # never below one word, only as much as needed to satisfy the hard
            # total limit.
            additional_reduction = projected - hard_total
            for number in sorted(selected, key=lambda value: (-counts[value], value)):
                target = max(1, conservative[number])
                available = max(0, target - 1)
                decrease = min(available, additional_reduction)
                conservative[number] = target - decrease
                additional_reduction -= decrease
                if additional_reduction == 0:
                    break
            projected = current_total - sum(
                max(0, counts[number] - max(1, conservative[number])) for number in selected
            )
        if projected > hard_total:
            raise TargetedCorrectionError(
                "targeted total narration correction cannot satisfy the hard total without empty narration"
            )

    if not selected:
        raise TargetedCorrectionError("no narration scenes were available for targeted correction")

    plans = []
    for number in sorted(selected):
        hard_budget = budgets[number]
        conservative_target = conservative_target_words(hard_budget)
        requested_target = max(1, conservative[number])
        plans.append(
            TargetedScenePlan(
                scene_number=number,
                current_word_count=counts[number],
                hard_word_budget=hard_budget,
                conservative_target_words=conservative_target,
                requested_target_words=requested_target,
                requested_reduction=max(0, counts[number] - requested_target),
            )
        )

    projected_total = current_total - sum(plan.requested_reduction for plan in plans)
    if total_violation and projected_total > hard_total:
        raise TargetedCorrectionError(
            "targeted correction plan cannot satisfy the hard total narration limit"
        )
    return TargetedCorrectionPlan(
        target_scene_numbers=[plan.scene_number for plan in plans],
        scenes=plans,
        current_total_words=current_total,
        hard_total_words=hard_total,
        conservative_total_target_words=conservative_total,
        projected_total_words=projected_total,
        requested_total_reduction=current_total - projected_total,
    )


def parse_targeted_response(
    response_data: Any,
    expected_scene_numbers: set[int],
) -> TargetedCorrectionResponse:
    """Parse and enforce the exact expected replacement set."""

    try:
        response = TargetedCorrectionResponse.model_validate(response_data)
    except ValidationError as error:
        raise TargetedCorrectionError(f"targeted response validation failed: {error}") from error
    actual = {replacement.scene_number for replacement in response.replacements}
    missing = expected_scene_numbers - actual
    unexpected = actual - expected_scene_numbers
    if missing or unexpected:
        details = []
        if missing:
            details.append(f"missing scenes: {sorted(missing)}")
        if unexpected:
            details.append(f"unexpected scenes: {sorted(unexpected)}")
        raise TargetedCorrectionError("targeted response scene set mismatch: " + "; ".join(details))
    return response


def merge_targeted_response(
    previous_storyboard: StoryboardResponse,
    response_data: Any,
    plan: TargetedCorrectionPlan,
) -> tuple[dict[str, Any], dict[str, Any]]:
    """Merge only narration replacements and report changed fields."""

    response = parse_targeted_response(response_data, set(plan.target_scene_numbers))
    merged = deepcopy(previous_storyboard.model_dump(mode="python"))
    replacement_by_scene = {
        replacement.scene_number: replacement.narration for replacement in response.replacements
    }
    changed_fields: list[str] = []
    for scene in merged["scenes"]:
        number = scene["scene_number"]
        if number in replacement_by_scene:
            new_narration = replacement_by_scene[number]
            if scene["narration"] != new_narration:
                scene["narration"] = new_narration
                changed_fields.append(f"scenes[{number}].narration")

    expected_fields = {f"scenes[{number}].narration" for number in plan.target_scene_numbers}
    unauthorized = set(changed_fields) - expected_fields
    if unauthorized:
        raise TargetedCorrectionError(
            "targeted merge changed unauthorized fields: " + ", ".join(sorted(unauthorized))
        )
    return merged, {
        "status": "merged",
        "changed_fields": changed_fields,
        "expected_fields": sorted(expected_fields),
        "replacement_count": len(response.replacements),
    }


def narration_violation_measure(result: ProductionValidationResult) -> int:
    """Measure remaining narration excess; lower is better, zero passes."""

    measure = 0
    for issue in result.violations:
        if issue.rule_id == "PROD-NARRATION-TOTAL-001":
            measure += max(
                0,
                int(issue.actual.get("total_narration_words", 0))
                - int(issue.expected.get("maximum_total_narration_words", 0)),
            )
        elif issue.rule_id == "PROD-NARRATION-SCENE-001":
            measure += max(
                0,
                int(issue.actual.get("word_count", 0))
                - int(issue.expected.get("maximum_words", 0)),
            )
    return measure
