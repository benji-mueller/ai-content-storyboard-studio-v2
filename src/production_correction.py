"""Bounded, offline-testable correction control for production validation.

The controller coordinates structural validation, deterministic production
validation and an injected revision function. It does not call an API, build
Notion records, mutate inputs, or implement pipeline integration.
"""

from __future__ import annotations

from copy import deepcopy
from typing import Any, Callable, Literal

from pydantic import BaseModel, ConfigDict, Field, StrictInt, ValidationError

from .input_validation import InputData
from .output_validation import (
    OutputValidationError,
    StoryboardResponse,
    validate_llm_response,
)
from .production_validation import (
    INITIAL_PRODUCTION_PROFILE,
    ProductionConfigurationError,
    ProductionProfile,
    ProductionValidationResult,
    validate_production,
)
from .targeted_correction import (
    TargetedCorrectionError,
    build_targeted_plan,
    merge_targeted_response,
    narration_violation_measure,
)


RevisionFunction = Callable[["CorrectionRequest"], Any]
StructuralStatus = Literal["passed", "failed", "not_run"]


class CorrectionRequest(BaseModel):
    """Structured, data-only input supplied to one revision function call."""

    model_config = ConfigDict(extra="forbid")

    attempt_number: StrictInt
    source: dict[str, Any]
    creative_brief: dict[str, Any]
    previous_storyboard: dict[str, Any]
    production_profile: dict[str, Any]
    validation_feedback: dict[str, Any]
    correction_strategy: Literal["full_storyboard", "targeted_narration"] = "full_storyboard"
    target_scene_numbers: list[StrictInt] = Field(default_factory=list)
    target_scene_plans: list[dict[str, Any]] = Field(default_factory=list)


class StructuralValidationOutcome(BaseModel):
    """The structural validation status for one generated storyboard."""

    model_config = ConfigDict(extra="forbid")

    status: StructuralStatus
    error: str | None = None


class CorrectionAttempt(BaseModel):
    """Evidence for one initial generation or correction attempt."""

    model_config = ConfigDict(extra="forbid")

    attempt_number: StrictInt
    generated_storyboard: Any | None = None
    structural_validation: StructuralValidationOutcome
    production_validation: ProductionValidationResult | None = None
    corrective_feedback: dict[str, Any] | None = None
    accepted: bool
    termination_reason: str | None = None
    revision_error: str | None = None
    correction_strategy: Literal["full_storyboard", "targeted_narration"] = "full_storyboard"
    target_plan: dict[str, Any] | None = None
    merge_result: dict[str, Any] | None = None
    no_progress: bool = False


class CorrectionResult(BaseModel):
    """Final bounded-correction result with complete in-memory attempt history."""

    model_config = ConfigDict(extra="forbid")

    accepted: bool
    final_storyboard: StoryboardResponse | None = None
    attempts: list[CorrectionAttempt]
    revision_requests: list[CorrectionRequest] = Field(default_factory=list)
    correction_attempts_used: StrictInt
    termination_reason: str


def _storyboard_evidence(storyboard: Any) -> Any:
    """Return an independent evidence representation without mutating input data."""

    if isinstance(storyboard, BaseModel):
        return deepcopy(storyboard.model_dump(mode="python"))
    return deepcopy(storyboard)


def _validation_feedback(result: ProductionValidationResult) -> dict[str, Any]:
    """Create JSON-ready feedback containing all production results."""

    return deepcopy(result.model_dump(mode="json"))


def _structural_failure(error: Exception) -> StructuralValidationOutcome:
    return StructuralValidationOutcome(status="failed", error=str(error))


def _validate_structure(
    storyboard_data: Any,
    original_input: InputData,
) -> tuple[StoryboardResponse | None, StructuralValidationOutcome]:
    try:
        validated = validate_llm_response(storyboard_data, original_input)
    except (OutputValidationError, ValidationError) as error:
        return None, _structural_failure(error)
    return validated, StructuralValidationOutcome(status="passed")


def _configuration_failure(message: str) -> CorrectionResult:
    return CorrectionResult(
        accepted=False,
        final_storyboard=None,
        attempts=[],
        revision_requests=[],
        correction_attempts_used=0,
        termination_reason=f"configuration_error: {message}",
    )


def run_bounded_correction(
    original_input: InputData,
    initial_storyboard: Any,
    *,
    profile: ProductionProfile = INITIAL_PRODUCTION_PROFILE,
    revision_function: RevisionFunction,
    correction_strategy: str = "full_storyboard",
) -> CorrectionResult:
    """Run a bounded correction loop using an injected revision function.

    The initial generation is attempt zero. Only blocking production errors
    trigger a revision. Structural failures, configuration errors and revision
    exceptions terminate safely without another revision request.
    """

    try:
        validated_profile = ProductionProfile.model_validate(profile)
    except (ValidationError, TypeError, ValueError) as error:
        return _configuration_failure(str(error))

    if not isinstance(original_input, InputData):
        return _configuration_failure("original_input must be a validated InputData instance")
    if not callable(revision_function):
        return _configuration_failure("revision_function must be callable")
    if correction_strategy not in {"full_storyboard", "targeted_narration"}:
        return _configuration_failure(f"unknown correction strategy '{correction_strategy}'")

    current_data = _storyboard_evidence(initial_storyboard)
    attempts: list[CorrectionAttempt] = []
    revision_requests: list[CorrectionRequest] = []
    correction_attempts_used = 0

    validated_storyboard, structural = _validate_structure(current_data, original_input)
    if validated_storyboard is None:
        initial_termination = (
            "targeted_correction_not_applicable"
            if correction_strategy == "targeted_narration"
            else "initial_structural_validation_failed"
        )
        attempts.append(
            CorrectionAttempt(
                attempt_number=0,
                generated_storyboard=current_data,
                structural_validation=structural,
                accepted=False,
                correction_strategy=correction_strategy,
                termination_reason=initial_termination,
            )
        )
        return CorrectionResult(
            accepted=False,
            final_storyboard=None,
            attempts=attempts,
            revision_requests=revision_requests,
            correction_attempts_used=0,
            termination_reason=initial_termination,
        )

    try:
        production = validate_production(
            validated_storyboard,
            validated_profile,
            creative_brief_duration_seconds=original_input.creative_brief.duration_seconds,
        )
    except (ProductionConfigurationError, ValidationError, TypeError, ValueError) as error:
        attempts.append(
            CorrectionAttempt(
                attempt_number=0,
                generated_storyboard=current_data,
                structural_validation=structural,
                accepted=False,
                correction_strategy=correction_strategy,
                termination_reason="initial_production_configuration_failed",
                revision_error=str(error),
            )
        )
        return CorrectionResult(
            accepted=False,
            final_storyboard=None,
            attempts=attempts,
            revision_requests=revision_requests,
            correction_attempts_used=0,
            termination_reason="initial_production_configuration_failed",
        )

    feedback = _validation_feedback(production) if not production.passed else None
    initial_termination = "accepted_initial_storyboard" if production.passed else None
    attempts.append(
        CorrectionAttempt(
            attempt_number=0,
            generated_storyboard=current_data,
            structural_validation=structural,
            production_validation=production,
            corrective_feedback=feedback,
            accepted=production.passed,
            correction_strategy=correction_strategy,
            termination_reason=initial_termination,
        )
    )
    if production.passed:
        return CorrectionResult(
            accepted=True,
            final_storyboard=validated_storyboard,
            attempts=attempts,
            revision_requests=revision_requests,
            correction_attempts_used=0,
            termination_reason="accepted_initial_storyboard",
        )

    if correction_strategy == "targeted_narration":
        try:
            build_targeted_plan(validated_storyboard, production, validated_profile)
        except TargetedCorrectionError as error:
            attempts[-1].termination_reason = "targeted_correction_not_applicable"
            attempts[-1].revision_error = str(error)
            return CorrectionResult(
                accepted=False,
                final_storyboard=None,
                attempts=attempts,
                revision_requests=revision_requests,
                correction_attempts_used=0,
                termination_reason="targeted_correction_not_applicable",
            )

    while correction_attempts_used < validated_profile.maximum_correction_attempts:
        correction_attempts_used += 1
        targeted_plan = None
        if correction_strategy == "targeted_narration":
            try:
                targeted_plan = build_targeted_plan(
                    validated_storyboard, production, validated_profile
                )
            except TargetedCorrectionError as error:
                attempts[-1].termination_reason = "targeted_correction_not_applicable"
                attempts[-1].revision_error = str(error)
                return CorrectionResult(
                    accepted=False,
                    final_storyboard=None,
                    attempts=attempts,
                    revision_requests=revision_requests,
                    correction_attempts_used=correction_attempts_used - 1,
                    termination_reason="targeted_correction_not_applicable",
                )
        request = CorrectionRequest(
            attempt_number=correction_attempts_used,
            source=deepcopy(original_input.source.model_dump(mode="python")),
            creative_brief=deepcopy(original_input.creative_brief.model_dump(mode="python")),
            previous_storyboard=deepcopy(current_data),
            production_profile=deepcopy(validated_profile.model_dump(mode="json")),
            validation_feedback=deepcopy(feedback or {}),
            correction_strategy=correction_strategy,
            target_scene_numbers=(
                list(targeted_plan.target_scene_numbers) if targeted_plan is not None else []
            ),
            target_scene_plans=(
                [scene.model_dump(mode="json") for scene in targeted_plan.scenes]
                if targeted_plan is not None
                else []
            ),
        )
        # Keep immutable evidence separate from the object supplied to the
        # revision function, which may be an injected offline test double.
        revision_requests.append(deepcopy(request))
        try:
            revised_data = revision_function(request)
        except Exception as error:  # noqa: BLE001 - safe controller boundary
            attempts.append(
                CorrectionAttempt(
                    attempt_number=correction_attempts_used,
                    generated_storyboard=None,
                    structural_validation=StructuralValidationOutcome(
                        status="not_run", error="Revision did not return a storyboard."
                    ),
                    corrective_feedback=deepcopy(feedback),
                    accepted=False,
                    correction_strategy=correction_strategy,
                    target_plan=(targeted_plan.model_dump(mode="json") if targeted_plan else None),
                    termination_reason="revision_function_exception",
                    revision_error=f"{type(error).__name__}: {error}",
                )
            )
            return CorrectionResult(
                accepted=False,
                final_storyboard=None,
                attempts=attempts,
                revision_requests=revision_requests,
                correction_attempts_used=correction_attempts_used,
                termination_reason="revision_function_exception",
            )

        if targeted_plan is not None:
            try:
                current_data, merge_result = merge_targeted_response(
                    validated_storyboard, revised_data, targeted_plan
                )
            except TargetedCorrectionError as error:
                attempts.append(
                    CorrectionAttempt(
                        attempt_number=correction_attempts_used,
                        generated_storyboard=_storyboard_evidence(revised_data),
                        structural_validation=StructuralValidationOutcome(
                            status="not_run", error=str(error)
                        ),
                        corrective_feedback=deepcopy(feedback),
                        accepted=False,
                        correction_strategy=correction_strategy,
                        target_plan=targeted_plan.model_dump(mode="json"),
                        merge_result={"status": "rejected", "error": str(error)},
                        termination_reason="targeted_response_invalid",
                    )
                )
                return CorrectionResult(
                    accepted=False,
                    final_storyboard=None,
                    attempts=attempts,
                    revision_requests=revision_requests,
                    correction_attempts_used=correction_attempts_used,
                    termination_reason="targeted_response_invalid",
                )
        else:
            current_data = _storyboard_evidence(revised_data)
            merge_result = None
        revised_storyboard, revised_structural = _validate_structure(current_data, original_input)
        if revised_storyboard is None:
            attempts.append(
                CorrectionAttempt(
                    attempt_number=correction_attempts_used,
                    generated_storyboard=current_data,
                    structural_validation=revised_structural,
                    corrective_feedback=deepcopy(feedback),
                    accepted=False,
                    correction_strategy=correction_strategy,
                    target_plan=(targeted_plan.model_dump(mode="json") if targeted_plan else None),
                    merge_result=merge_result,
                    termination_reason="revised_structural_validation_failed",
                )
            )
            return CorrectionResult(
                accepted=False,
                final_storyboard=None,
                attempts=attempts,
                revision_requests=revision_requests,
                correction_attempts_used=correction_attempts_used,
                termination_reason="revised_structural_validation_failed",
            )

        try:
            revised_production = validate_production(
                revised_storyboard,
                validated_profile,
                creative_brief_duration_seconds=original_input.creative_brief.duration_seconds,
            )
        except (ProductionConfigurationError, ValidationError, TypeError, ValueError) as error:
            attempts.append(
                CorrectionAttempt(
                    attempt_number=correction_attempts_used,
                    generated_storyboard=current_data,
                    structural_validation=revised_structural,
                    production_validation=None,
                    corrective_feedback=deepcopy(feedback),
                    accepted=False,
                    correction_strategy=correction_strategy,
                    target_plan=(targeted_plan.model_dump(mode="json") if targeted_plan else None),
                    merge_result=merge_result,
                    termination_reason="revised_production_configuration_failed",
                    revision_error=str(error),
                )
            )
            return CorrectionResult(
                accepted=False,
                final_storyboard=None,
                attempts=attempts,
                revision_requests=revision_requests,
                correction_attempts_used=correction_attempts_used,
                termination_reason="revised_production_configuration_failed",
            )

        feedback = _validation_feedback(revised_production)
        no_progress = False
        if targeted_plan is not None and not revised_production.passed:
            remaining_rule_ids = {issue.rule_id for issue in revised_production.violations}
            if remaining_rule_ids - {"PROD-NARRATION-TOTAL-001", "PROD-NARRATION-SCENE-001"}:
                no_progress = True
            else:
                no_progress = narration_violation_measure(revised_production) >= narration_violation_measure(production)
        is_last_allowed_attempt = (
            correction_attempts_used >= validated_profile.maximum_correction_attempts
        )
        termination_reason = (
            "accepted_after_correction"
            if revised_production.passed
            else "no_progress"
            if no_progress
            else "maximum_correction_attempts_reached"
            if is_last_allowed_attempt
            else None
        )
        attempts.append(
            CorrectionAttempt(
                attempt_number=correction_attempts_used,
                generated_storyboard=current_data,
                structural_validation=revised_structural,
                production_validation=revised_production,
                corrective_feedback=deepcopy(feedback),
                accepted=revised_production.passed,
                correction_strategy=correction_strategy,
                target_plan=(targeted_plan.model_dump(mode="json") if targeted_plan else None),
                merge_result=merge_result,
                no_progress=no_progress,
                termination_reason=termination_reason,
            )
        )
        if revised_production.passed:
            return CorrectionResult(
                accepted=True,
                final_storyboard=revised_storyboard,
                attempts=attempts,
                revision_requests=revision_requests,
                correction_attempts_used=correction_attempts_used,
                termination_reason="accepted_after_correction",
            )
        if no_progress:
            return CorrectionResult(
                accepted=False,
                final_storyboard=None,
                attempts=attempts,
                revision_requests=revision_requests,
                correction_attempts_used=correction_attempts_used,
                termination_reason="no_progress",
            )
        if targeted_plan is not None:
            validated_storyboard = revised_storyboard
            production = revised_production

    return CorrectionResult(
        accepted=False,
        final_storyboard=None,
        attempts=attempts,
        revision_requests=revision_requests,
        correction_attempts_used=correction_attempts_used,
        termination_reason="maximum_correction_attempts_reached",
    )
