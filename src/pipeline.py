"""Unified, bounded orchestration for storyboard and media production."""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import tempfile
import time
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable, Literal
from uuid import uuid4

from pydantic import BaseModel, ConfigDict, Field, StrictFloat, StrictInt, StrictStr, field_validator

from .error_formatting import format_validation_error
from .evidence import sanitize_error_message
from .input_validation import InputData, load_input_file
from .integration import run_integration
from .media.audio import AudioGenerationConfig, generate_project_audio
from .media.contracts import ProjectImagePromptCollection, VisualIdentity
from .media.exports import export_html
from .media.image_generation import ImageGenerationConfig, generate_project_images
from .media.prompts import build_project_image_prompts, load_final_output_record
from .media.visual_identity_generation import generate_visual_identity
from .output_validation import FinalOutputRecord
from .production_validation import ProductionConfigurationError, resolve_production_profile


class PipelineError(RuntimeError):
    """Raised when a pipeline stage cannot complete safely."""


class PipelineConfig(BaseModel):
    """Validated configuration for one pipeline plan or live run."""

    model_config = ConfigDict(extra="forbid", strict=True, allow_inf_nan=False)

    input_path: Path
    production_profile: StrictStr | None = None
    correction_strategy: Literal["full_storyboard", "targeted_narration"] = "full_storyboard"
    image_model: StrictStr = "gpt-image-2.6-flare"
    image_quality: Literal["low", "medium", "high", "xhigh", "max"] = "low"
    max_image_requests: StrictInt = Field(default=6, gt=0)
    image_budget_limit_usd: StrictFloat = Field(default=2.0, gt=0)
    audio_model: StrictStr = "gpt-4o-mini-tts"
    audio_voice: StrictStr = "marin"
    audio_speed: StrictFloat = Field(default=1.0, gt=0, le=4)
    audio_instructions: StrictStr = AudioGenerationConfig().instructions
    max_audio_requests: StrictInt = Field(default=6, gt=0)
    output_root: Path = Path("media_production")

    @field_validator(
        "production_profile", "image_model", "audio_model", "audio_voice", "audio_instructions"
    )
    @classmethod
    def optional_text_must_not_be_empty(cls, value: str | None) -> str | None:
        if value is not None and not value.strip():
            raise ValueError("must not be empty")
        return value


@dataclass(frozen=True)
class PipelineDependencies:
    """Injectable stage functions used by offline tests and future adapters."""

    integration_runner: Callable[..., Any] = run_integration
    identity_runner: Callable[..., dict[str, Any]] = generate_visual_identity
    image_runner: Callable[..., dict[str, Any]] = generate_project_images
    audio_runner: Callable[..., dict[str, Any]] = generate_project_audio
    export_runner: Callable[..., dict[str, Any]] = export_html


def _write_once(path: Path, payload: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    file_descriptor, temporary_name = tempfile.mkstemp(prefix=f".{path.name}.", dir=path.parent)
    os.close(file_descriptor)
    temporary = Path(temporary_name)
    try:
        temporary.write_text(json.dumps(payload, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
        os.link(temporary, path)
    except FileExistsError as error:
        raise PipelineError(f"refusing to overwrite pipeline evidence: {path}") from error
    finally:
        temporary.unlink(missing_ok=True)


def _stage(name: str, stages: list[dict[str, Any]], function: Callable[[], Any]) -> Any:
    started = time.perf_counter()
    try:
        result = function()
    except Exception as error:
        stages.append({
            "name": name,
            "status": "failed",
            "duration_seconds": round(time.perf_counter() - started, 3),
            "error": sanitize_error_message(error),
        })
        raise
    artifacts = {}
    metrics = {}
    if isinstance(result, dict):
        for key in (
            "identity_path", "prompts_path", "manifest_path", "evidence_path",
            "output_path", "audio_manifest_path", "audio_evidence_path",
        ):
            if result.get(key):
                artifacts[key] = result[key]
        for key in (
            "usage", "estimated_cost_usd", "cumulative_estimated_cost_usd",
            "preflight_estimated_cost_usd", "production_ready", "planned_requests",
            "completed_requests", "planned_images", "generated_images", "reused_images",
            "duration_seconds",
        ):
            if key in result:
                metrics[key] = result[key]
    stages.append({
        "name": name,
        "status": "completed",
        "duration_seconds": round(time.perf_counter() - started, 3),
        "artifacts": artifacts,
        "metrics": metrics,
    })
    return result


def _mark_skipped(stages: list[dict[str, Any]], names: list[str], reason: str) -> None:
    for name in names:
        stages.append({"name": name, "status": "skipped", "reason": reason})


def _collision_paths(project_root: Path) -> list[str]:
    candidates = [
        project_root / "visual_identity.json",
        project_root / "image_prompts.json",
        project_root / "manifest.json",
        project_root / "audio_manifest.json",
        project_root / "exports/storyboard_multimedia.html",
    ]
    return [str(path) for path in candidates if path.exists()]


def _validate_configuration(config: PipelineConfig, input_data: InputData) -> tuple[str | None, Any | None]:
    selected_name = None
    selected_profile = None
    if config.correction_strategy == "targeted_narration" and config.production_profile is None:
        raise PipelineError("targeted_narration correction requires an active production profile")
    if config.production_profile is not None:
        try:
            selected_name, selected_profile = resolve_production_profile(config.production_profile)
        except (ProductionConfigurationError, ValueError, TypeError) as error:
            raise PipelineError(f"production profile validation failed: {error}") from error
        if selected_profile.required_total_duration_seconds != input_data.creative_brief.duration_seconds:
            raise PipelineError("selected production profile duration is incompatible with the creative brief")
        if config.max_image_requests < selected_profile.required_scene_count:
            raise PipelineError("max_image_requests is below the selected profile scene count")
        if config.max_audio_requests < selected_profile.required_scene_count:
            raise PipelineError("max_audio_requests is below the selected profile scene count")
    return selected_name, selected_profile


def run_pipeline(
    config: PipelineConfig,
    *,
    live: bool = False,
    dependencies: PipelineDependencies | None = None,
    progress: Callable[[str], None] | None = None,
) -> dict[str, Any]:
    """Run a dry plan or bounded unified storyboard/media pipeline."""

    dependencies = dependencies or PipelineDependencies()
    progress = progress or (lambda _message: None)
    started = time.perf_counter()
    run_id = f"PIPELINE-{datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%S%fZ')}-{uuid4().hex[:8]}"
    input_data = load_input_file(config.input_path)
    input_hash = hashlib.sha256(config.input_path.read_bytes()).hexdigest()
    profile_name, profile = _validate_configuration(config, input_data)
    project_root = config.output_root / input_data.creative_brief.project_id
    image_config = ImageGenerationConfig(
        model=config.image_model,
        quality=config.image_quality,
        max_images=config.max_image_requests,
        budget_limit_usd=config.image_budget_limit_usd,
    )
    audio_config = AudioGenerationConfig(
        model=config.audio_model,
        voice=config.audio_voice,
        speed=config.audio_speed,
        instructions=config.audio_instructions,
        max_requests=config.max_audio_requests,
    )
    max_correction_requests = profile.maximum_correction_attempts if profile is not None else 0
    plan = {
        "project_id": input_data.creative_brief.project_id,
        "run_id": run_id,
        "production_profile": profile_name,
        "correction_strategy": config.correction_strategy,
        "max_requests": {
            "storyboard_initial": 1,
            "storyboard_corrections": max_correction_requests,
            "visual_identity": 1,
            "images": image_config.max_images,
            "audio": audio_config.max_requests,
        },
        "preflight_estimates": {
            "image_usd": round(image_config.max_images * image_config.preflight_cost_per_image_usd, 8),
            "audio_usd": round(audio_config.max_requests * audio_config.preflight_cost_per_request_usd, 8),
            "limitations": "Application-side planning estimates, not provider billing caps; actual usage may be unavailable.",
        },
        "stages": [
            "input_and_configuration_validation", "storyboard_and_notion_delivery",
            "visual_identity_and_prompts", "illustrations", "narration", "multimedia_html_export",
        ],
    }
    if not live:
        plan["status"] = "dry_run"
        plan["external_api_requests"] = 0
        plan["notion_writes"] = 0
        return plan

    collisions = _collision_paths(project_root)
    if collisions:
        raise PipelineError("existing project outputs would be overwritten: " + ", ".join(collisions))

    stages: list[dict[str, Any]] = []
    captured: dict[str, Any] = {}

    def capture_final_record(record: FinalOutputRecord, path: Path) -> None:
        captured["record"] = record
        captured["record_path"] = path

    try:
        progress("Storyboard and Notion delivery")
        _stage(
            "storyboard_and_notion_delivery",
            stages,
            lambda: dependencies.integration_runner(
                config.input_path,
                production_profile=config.production_profile,
                correction_strategy=config.correction_strategy,
                final_record_sink=capture_final_record,
            ),
        )
        if "record" not in captured or "record_path" not in captured:
            raise PipelineError("integration did not return the validated FinalOutputRecord path")
        record: FinalOutputRecord = captured["record"]
        record_path: Path = captured["record_path"]
        record, storyboard_hash = load_final_output_record(record_path)

        progress("Visual identity and deterministic prompts")
        identity_result = _stage(
            "visual_identity_and_prompts",
            stages,
            lambda: dependencies.identity_runner(
                input_data, record, storyboard_hash, project_root, live=True
            ),
        )
        identity = VisualIdentity.model_validate_json(
            Path(identity_result["identity_path"]).read_text(encoding="utf-8")
        )
        prompts = ProjectImagePromptCollection.model_validate_json(
            Path(identity_result["prompts_path"]).read_text(encoding="utf-8")
        )

        progress("Illustrations")
        image_result = _stage(
            "illustrations",
            stages,
            lambda: dependencies.image_runner(
                record, storyboard_hash, record_path, identity, prompts, project_root,
                config=image_config, live=True,
            ),
        )

        progress("Narration")
        audio_result = _stage(
            "narration",
            stages,
            lambda: dependencies.audio_runner(
                record, storyboard_hash, project_root, config=audio_config, live=True,
            ),
        )
        audio_manifest_path = audio_result.get("manifest_path")
        if not audio_manifest_path:
            raise PipelineError("audio stage did not return a manifest path")

        progress("Multimedia HTML export")
        export_path = project_root / "exports/storyboard_multimedia.html"
        export_result = _stage(
            "multimedia_html_export",
            stages,
            lambda: dependencies.export_runner(
                record_path,
                image_result["manifest_path"],
                project_root,
                export_path,
                audio_manifest_path=audio_manifest_path,
            ),
        )
        production_ready = bool(audio_result.get("production_ready", True))
        summary = {
            "project_id": record.project_id,
            "pipeline_run_id": run_id,
            "input_sha256": input_hash,
            "configuration": config.model_dump(mode="json"),
            "stages": stages,
            "artifact_paths": {
                "final_output_record": str(record_path),
                "visual_identity": identity_result["identity_path"],
                "image_prompts": identity_result["prompts_path"],
                "image_manifest": image_result["manifest_path"],
                "audio_manifest": audio_manifest_path,
                "html": export_result.get("output_path", str(export_path)),
            },
            "production_ready": production_ready,
            "final_status": "completed" if production_ready else "draft_preview",
            "human_review_required": True,
            "total_elapsed_seconds": round(time.perf_counter() - started, 3),
        }
        summary_path = project_root / "evidence/pipeline_summary.json"
        _write_once(summary_path, summary)
        summary["artifact_paths"]["pipeline_summary"] = str(summary_path)
        return summary
    except Exception as error:
        current_name = stages[-1]["name"] if stages else "input_and_configuration_validation"
        remaining = [
            "visual_identity_and_prompts", "illustrations", "narration", "multimedia_html_export"
        ]
        completed_names = {stage["name"] for stage in stages}
        _mark_skipped(stages, [name for name in remaining if name not in completed_names], f"upstream stage failed: {current_name}")
        failure = {
            "project_id": input_data.creative_brief.project_id,
            "pipeline_run_id": run_id,
            "input_sha256": input_hash,
            "configuration": config.model_dump(mode="json"),
            "stages": stages,
            "final_status": "failed",
            "error": sanitize_error_message(error),
            "human_review_required": True,
            "total_elapsed_seconds": round(time.perf_counter() - started, 3),
        }
        _write_once(project_root / "evidence/pipeline_summary.json", failure)
        raise PipelineError(sanitize_error_message(error)) from error


def main() -> int:
    parser = argparse.ArgumentParser(description="Run the unified storyboard and media pipeline.")
    parser.add_argument("input_file")
    parser.add_argument("--production-profile")
    parser.add_argument("--correction-strategy", choices=("full_storyboard", "targeted_narration"), default="full_storyboard")
    parser.add_argument("--image-model", default="gpt-image-2.6-flare")
    parser.add_argument("--image-quality", choices=("low", "medium", "high", "xhigh", "max"), default="low")
    parser.add_argument("--max-image-requests", type=int, default=6)
    parser.add_argument("--image-budget-limit", type=float, default=2.0)
    parser.add_argument("--audio-model", default="gpt-4o-mini-tts")
    parser.add_argument("--voice", default="marin")
    parser.add_argument("--speed", type=float, default=1.0)
    parser.add_argument("--instructions", default=AudioGenerationConfig().instructions)
    parser.add_argument("--max-audio-requests", type=int, default=6)
    parser.add_argument("--output-root", default="media_production")
    parser.add_argument("--live", action="store_true")
    args = parser.parse_args()
    try:
        result = run_pipeline(PipelineConfig(
            input_path=Path(args.input_file),
            production_profile=args.production_profile,
            correction_strategy=args.correction_strategy,
            image_model=args.image_model,
            image_quality=args.image_quality,
            max_image_requests=args.max_image_requests,
            image_budget_limit_usd=args.image_budget_limit,
            audio_model=args.audio_model,
            audio_voice=args.voice,
            audio_speed=args.speed,
            audio_instructions=args.instructions,
            max_audio_requests=args.max_audio_requests,
            output_root=Path(args.output_root),
        ), live=args.live, progress=print)
    except Exception as error:
        print(f"Pipeline failed: {sanitize_error_message(error)}")
        return 1
    print(json.dumps(result, indent=2, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
