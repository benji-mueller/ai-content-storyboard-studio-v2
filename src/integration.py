"""End-to-end orchestration for the storyboard workflow."""

import argparse
import json
import os
import sys
from datetime import datetime, timezone
from pathlib import Path
from time import perf_counter
from typing import Any, Callable

from pydantic import ValidationError

from .evidence import EvidenceWriteError, EvidenceWriter, sanitize_error_message
from .error_formatting import format_validation_error
from .input_validation import InputData, load_input_file
from .llm_transform import (
    LLMTransformError,
    generate_storyboard,
    prepare_request,
    revise_storyboard,
    revise_targeted_narration,
)
from .notion_client import NotionClient, NotionClientError
from .output_validation import (
    OutputValidationError,
    StoryboardResponse,
    build_final_output,
    validate_llm_response,
)
from .production_correction import CorrectionRequest, run_bounded_correction
from .production_validation import (
    ProductionConfigurationError,
    ProductionProfile,
    resolve_production_profile,
)


class IntegrationError(Exception):
    """Raised when an integration stage cannot complete."""


InputLoader = Callable[[str | Path], InputData]
ClientFactory = Callable[[], NotionClient]
StoryboardGenerator = Callable[[InputData], StoryboardResponse]
ProgressReporter = Callable[[str], None]
RevisionFunction = Callable[[CorrectionRequest], Any]
FinalRecordSink = Callable[[Any, Path], None]


def _timestamp() -> str:
    return datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")


def _validate_destination_response(response: Any) -> str:
    """Confirm that Notion returned a created page with a usable page ID."""

    if not isinstance(response, dict):
        raise IntegrationError("Destination returned an unexpected response format")
    if response.get("object") != "page":
        raise IntegrationError("Destination response did not confirm page creation")

    page_id = response.get("id")
    if not isinstance(page_id, str) or not page_id.strip():
        raise IntegrationError("Destination response did not contain a valid page ID")
    return page_id


def _record_failure(
    evidence: EvidenceWriter | None,
    *,
    project_id: str | None,
    started_at: str,
    last_completed_stage: str,
    error: Exception,
    llm_started: bool,
    llm_state: str,
    destination_confirmed: bool,
    metrics: dict[str, Any],
    workflow_started_at: float,
) -> None:
    """Save failure evidence without hiding the original workflow error."""

    if evidence is None:
        return

    try:
        if llm_started and not evidence.has_file("03_llm_response.json"):
            limitations = {
                "request_not_prepared": "The LLM request was not prepared or sent, so no response exists.",
                "request_prepared": "The LLM request was prepared but the API call was not attempted.",
                "api_call_attempted": "The API call was attempted, but the SDK did not expose response content.",
                "response_received": "A response was received, but response content was unavailable.",
                "response_content_unavailable": "A response was received, but response content was unavailable.",
            }
            evidence.write_json(
                "03_llm_response.json",
                {
                    "available": False,
                    "limitation": limitations.get(llm_state, "Response content was unavailable."),
                    "request_state": llm_state,
                },
            )
        metrics["total_workflow_duration_seconds"] = perf_counter() - workflow_started_at
        summary_error = sanitize_error_message(error)
        if destination_confirmed:
            summary_error = (
                "Notion page creation was confirmed, but evidence collection failed: "
                f"{summary_error}"
            )
        evidence.write_summary(
            status="failed",
            project_id=project_id,
            started_at=started_at,
            last_completed_stage=last_completed_stage,
            request_state=llm_state,
            error=summary_error,
            metrics=metrics,
        )
    except EvidenceWriteError as evidence_error:
        prefix = (
            "Notion page creation was confirmed; evidence collection also failed: "
            if destination_confirmed
            else ""
        )
        raise IntegrationError(
            f"{prefix}{sanitize_error_message(error)}; additionally, "
            f"evidence writing failed: {sanitize_error_message(evidence_error)}"
        ) from evidence_error


def run_integration(
    input_path: str | Path,
    *,
    notion_client_factory: ClientFactory = NotionClient,
    storyboard_generator: StoryboardGenerator = generate_storyboard,
    input_loader: InputLoader = load_input_file,
    progress: ProgressReporter = print,
    evidence_root: str | Path = "evidence/runs",
    production_profile: str | ProductionProfile | None = None,
    revision_function: RevisionFunction | None = None,
    correction_strategy: str = "full_storyboard",
    final_record_sink: FinalRecordSink | None = None,
) -> dict[str, Any]:
    """Run the workflow and return the confirmed Notion response."""

    started_at = _timestamp()
    evidence: EvidenceWriter | None = None
    project_id: str | None = None
    last_completed_stage = "none"
    llm_started = False
    llm_state = "request_not_prepared"
    destination_confirmed = False
    metrics: dict[str, Any] = {
        "requested_model": None,
        "actual_returned_model": None,
        "input_tokens": None,
        "output_tokens": None,
        "total_tokens": None,
        "openai_call_duration_seconds": None,
        "notion_duplicate_check_duration_seconds": None,
        "notion_delivery_duration_seconds": None,
        "total_workflow_duration_seconds": None,
        "production_profile": None,
        "correction_attempts": 0,
    }
    workflow_started_at = perf_counter()

    try:
        progress("Stage 1/6: loading and validating input")
        try:
            input_data = input_loader(input_path)
        except (
            FileNotFoundError,
            json.JSONDecodeError,
            UnicodeDecodeError,
            OSError,
            ValidationError,
        ) as error:
            evidence = EvidenceWriter(None, evidence_root)
            if isinstance(error, ValidationError):
                detail = format_validation_error(error)
            elif isinstance(error, json.JSONDecodeError):
                detail = f"Malformed JSON at line {error.lineno}, column {error.colno}"
            elif isinstance(error, UnicodeDecodeError):
                detail = "Input file is not valid UTF-8"
            else:
                detail = type(error).__name__
            raise IntegrationError(f"Input validation failed: {detail}") from error

        project_id = input_data.creative_brief.project_id
        evidence = EvidenceWriter(project_id, evidence_root)
        evidence.write_json("01_input.json", input_data.model_dump(mode="json"))
        last_completed_stage = "input_validation"

        selected_profile_name: str | None = None
        selected_profile: ProductionProfile | None = None
        if correction_strategy not in {"full_storyboard", "targeted_narration"}:
            raise IntegrationError(f"unknown correction strategy '{correction_strategy}'")
        if production_profile is not None:
            try:
                selected_profile_name, selected_profile = resolve_production_profile(
                    production_profile
                )
                if (
                    selected_profile.required_total_duration_seconds
                    != input_data.creative_brief.duration_seconds
                ):
                    raise ProductionConfigurationError(
                        "selected production profile duration is incompatible with the "
                        "creative brief duration"
                    )
                metrics["production_profile"] = selected_profile_name
                evidence.write_json(
                    "07_production_profile.json",
                    {
                        "selected": True,
                        "name": selected_profile_name,
                        "correction_strategy": correction_strategy,
                        "profile": selected_profile.model_dump(mode="json"),
                    },
                )
            except (ProductionConfigurationError, ValidationError, TypeError, ValueError) as error:
                evidence.write_json(
                    "07_production_profile.json",
                    {
                        "selected": True,
                        "name": production_profile if isinstance(production_profile, str) else "custom",
                    "correction_strategy": correction_strategy,
                        "valid": False,
                        "error": sanitize_error_message(error),
                    },
                )
                raise IntegrationError(f"Production profile validation failed: {error}") from error
        if correction_strategy == "targeted_narration" and selected_profile is None:
            raise IntegrationError(
                "targeted_narration correction requires an active production profile"
            )

        progress("Stage 2/6: initializing Notion client")
        try:
            notion_client = notion_client_factory()
        except NotionClientError as error:
            raise IntegrationError(f"Notion client initialization failed: {error}") from error

        progress(f"Stage 3/6: checking project_id '{project_id}' for duplicates")
        duplicate_check_started_at = perf_counter()
        try:
            if notion_client.project_exists(project_id):
                raise IntegrationError(
                    f"Duplicate assignment rejected: project_id '{project_id}' already exists"
                )
        except NotionClientError as error:
            raise IntegrationError(f"Early duplicate check failed: {error}") from error
        finally:
            metrics["notion_duplicate_check_duration_seconds"] = (
                perf_counter() - duplicate_check_started_at
            )
        last_completed_stage = "early_duplicate_check"

        progress("Stage 4/6: generating and validating storyboard")
        llm_started = True

        def save_llm_request(request: dict[str, Any]) -> None:
            metrics["requested_model"] = request.get("model")
            evidence.write_json("02_llm_request.json", request)

        def save_llm_response(response: dict[str, Any]) -> None:
            evidence.write_json("03_llm_response.json", response)

        def save_llm_state(state: str) -> None:
            nonlocal llm_state
            llm_state = state

        def save_llm_metrics(llm_metrics: dict[str, Any]) -> None:
            metrics.update(llm_metrics)

        if storyboard_generator is generate_storyboard:
            response = generate_storyboard(
                input_data,
                on_request=save_llm_request,
                on_response=save_llm_response,
                on_state=save_llm_state,
                on_metrics=save_llm_metrics,
            )
        else:
            response = storyboard_generator(input_data)

        if selected_profile is not None and not evidence.has_file("03_llm_response.json"):
            evidence.write_json(
                "03_llm_response.json",
                {
                    "available": True,
                    "source": "injected_storyboard_generator",
                    "content": response.model_dump_json(),
                },
            )

        validated_response = validate_llm_response(response.model_dump(), input_data)
        last_completed_stage = "llm_response_validation"

        if validated_response.status == "insufficient_information":
            warnings = "; ".join(validated_response.warnings)
            progress(f"Storyboard was not sufficient: {warnings}")
            raise IntegrationError(
                "LLM returned insufficient_information; no Notion page was created"
            )

        if selected_profile is not None:
            progress("Stage 4/6: validating production constraints and applying corrections")

            if revision_function is None:
                def live_revision(request: CorrectionRequest) -> StoryboardResponse:
                    previous = StoryboardResponse.model_validate(request.previous_storyboard)

                    def save_correction_request(request_evidence: dict[str, Any]) -> None:
                        evidence.write_json(
                            f"08_correction_llm_request_{request.attempt_number}.json",
                            request_evidence,
                        )

                    def save_correction_response(response_evidence: dict[str, Any]) -> None:
                        evidence.write_json(
                            f"09_correction_llm_response_{request.attempt_number}.json",
                            response_evidence,
                        )

                    def save_correction_state(state: str) -> None:
                        nonlocal llm_state
                        llm_state = state

                    def save_correction_metrics(correction_metrics: dict[str, Any]) -> None:
                        metrics.update(correction_metrics)

                    if correction_strategy == "targeted_narration":
                        return revise_targeted_narration(
                            input_data,
                            previous,
                            selected_profile,
                            request.model_dump(mode="json"),
                            attempt_number=request.attempt_number,
                            on_request=save_correction_request,
                            on_response=save_correction_response,
                            on_state=save_correction_state,
                            on_metrics=save_correction_metrics,
                        )
                    return revise_storyboard(
                        input_data,
                        previous,
                        selected_profile,
                        request.validation_feedback,
                        attempt_number=request.attempt_number,
                        on_request=save_correction_request,
                        on_response=save_correction_response,
                        on_state=save_correction_state,
                        on_metrics=save_correction_metrics,
                    )

                selected_revision_function: RevisionFunction = live_revision
            else:
                selected_revision_function = revision_function

            correction_result = run_bounded_correction(
                input_data,
                validated_response,
                profile=selected_profile,
                revision_function=selected_revision_function,
                correction_strategy=correction_strategy,
            )
            metrics["correction_attempts"] = correction_result.correction_attempts_used
            evidence.write_json(
                "08_production_attempts.json",
                {
                    "profile_name": selected_profile_name,
                    "correction_strategy": correction_strategy,
                    "profile": selected_profile.model_dump(mode="json"),
                    "accepted": correction_result.accepted,
                    "correction_attempts_used": correction_result.correction_attempts_used,
                    "termination_reason": correction_result.termination_reason,
                    "attempts": [
                        attempt.model_dump(mode="json") for attempt in correction_result.attempts
                    ],
                    "revision_requests": [
                        request.model_dump(mode="json")
                        for request in correction_result.revision_requests
                    ],
                },
            )
            last_completed_stage = "production_validation"
            if not correction_result.accepted or correction_result.final_storyboard is None:
                raise IntegrationError(
                    "Production correction failed: "
                    f"{correction_result.termination_reason}"
                )
            validated_response = correction_result.final_storyboard

        progress("Stage 5/6: constructing and delivering final draft record")
        final_record = build_final_output(validated_response, input_data)
        final_record_path = evidence.write_json(
            "04_output_record.json", final_record.model_dump(mode="json")
        )
        if final_record_sink is not None:
            final_record_sink(final_record, final_record_path)
        last_completed_stage = "final_output_validation"

        delivery_started_at = perf_counter()
        try:
            destination_response = notion_client.create_storyboard(
                final_record.model_dump(mode="json")
            )
        except NotionClientError as error:
            raise IntegrationError(f"Notion delivery failed: {error}") from error
        finally:
            metrics["notion_delivery_duration_seconds"] = (
                perf_counter() - delivery_started_at
            )

        try:
            page_id = _validate_destination_response(destination_response)
        except IntegrationError:
            # Preserve an unexpected response when the evidence write itself works.
            evidence.write_notion_response(destination_response)
            raise
        destination_confirmed = True
        last_completed_stage = "destination_confirmed"
        evidence.write_notion_response(destination_response)

        progress("Stage 6/6: confirming destination response")
        last_completed_stage = "notion_delivery"
        metrics["total_workflow_duration_seconds"] = perf_counter() - workflow_started_at
        evidence.write_summary(
            status="success",
            project_id=project_id,
            started_at=started_at,
            last_completed_stage=last_completed_stage,
            request_state=llm_state,
            metrics=metrics,
        )
        progress("Storyboard delivered successfully.")
        return destination_response
    except (IntegrationError, LLMTransformError, OutputValidationError, ValidationError) as error:
        _record_failure(
            evidence,
            project_id=project_id,
            started_at=started_at,
            last_completed_stage=last_completed_stage,
            error=error,
            llm_started=llm_started,
            llm_state=llm_state,
            destination_confirmed=destination_confirmed,
            metrics=metrics,
            workflow_started_at=workflow_started_at,
        )
        if isinstance(error, IntegrationError):
            raise IntegrationError(sanitize_error_message(error)) from error
        raise IntegrationError(sanitize_error_message(error)) from error
    except EvidenceWriteError as error:
        _record_failure(
            evidence,
            project_id=project_id,
            started_at=started_at,
            last_completed_stage=last_completed_stage,
            error=error,
            llm_started=llm_started,
            llm_state=llm_state,
            destination_confirmed=destination_confirmed,
            metrics=metrics,
            workflow_started_at=workflow_started_at,
        )
        if destination_confirmed:
            message = (
                "Notion page creation was confirmed, but evidence collection failed: "
                f"{sanitize_error_message(error)}"
            )
        else:
            message = f"Evidence writing failed: {sanitize_error_message(error)}"
        raise IntegrationError(message) from error


def main() -> int:
    """Run the integration from a local input JSON path."""

    parser = argparse.ArgumentParser(description="Run the storyboard integration workflow.")
    parser.add_argument("input_file", help="Path to the input JSON file")
    parser.add_argument(
        "--production-profile",
        metavar="NAME",
        help="Explicit production profile name, for example beginner_60s",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Print the prepared request and selected profile without external API calls",
    )
    parser.add_argument(
        "--correction-strategy",
        choices=("full_storyboard", "targeted_narration"),
        default="full_storyboard",
        help="Correction strategy used when a production profile is selected",
    )
    args = parser.parse_args()

    try:
        if args.dry_run:
            input_data = load_input_file(args.input_file)
            selected_profile_name = None
            selected_profile = None
            if args.correction_strategy == "targeted_narration" and args.production_profile is None:
                raise ProductionConfigurationError(
                    "targeted_narration correction requires an active production profile"
                )
            if args.production_profile is not None:
                selected_profile_name, selected_profile = resolve_production_profile(
                    args.production_profile
                )
                if (
                    selected_profile.required_total_duration_seconds
                    != input_data.creative_brief.duration_seconds
                ):
                    raise ProductionConfigurationError(
                        "selected production profile duration is incompatible with the "
                        "creative brief duration"
                    )
            model = os.getenv("OPENAI_MODEL") or "<OPENAI_MODEL not set>"
            request = prepare_request(input_data, model=model)
            print(
                json.dumps(
                    {
                        "dry_run": True,
                        "production_profile": (
                            {
                                "name": selected_profile_name,
                                "correction_strategy": args.correction_strategy,
                                "profile": selected_profile.model_dump(mode="json"),
                            }
                            if selected_profile is not None
                            else None
                        ),
                        "request": {
                            "model": request["model"],
                            "messages": request["messages"],
                            "response_format": "StoryboardResponse",
                        },
                    },
                    indent=2,
                    ensure_ascii=False,
                )
            )
            return 0
        run_integration(
            args.input_file,
            production_profile=args.production_profile,
            correction_strategy=args.correction_strategy,
        )
    except (IntegrationError, ProductionConfigurationError, ValidationError) as error:
        print(f"Integration failed: {error}", file=sys.stderr)
        return 1

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
