"""Bounded OpenAI image generation for validated media projects."""

from __future__ import annotations

import argparse
import base64
import hashlib
import io
import json
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable

from openai import OpenAI
from PIL import Image, UnidentifiedImageError
from pydantic import BaseModel, ConfigDict, Field, StrictFloat, StrictInt, StrictStr

from ..output_validation import FinalOutputRecord
from .assets import sha256_file, validate_asset_manifest
from .contracts import (
    AssetEntry,
    ImageGenerationSettings,
    ImagePrompt,
    ProjectImagePromptCollection,
    VisualAssetManifest,
    VisualIdentity,
)
from .prompts import load_final_output_record


DEFAULT_MODEL = "gpt-image-2.6-flare"
DEFAULT_QUALITY = "low"
DEFAULT_SIZE = "1536x1024"
DEFAULT_OUTPUT_FORMAT = "png"
DEFAULT_TIMEOUT_SECONDS = 120
DEFAULT_MAX_RETRIES = 0
DEFAULT_MAX_IMAGES = 6
DEFAULT_BUDGET_LIMIT_USD = 2.0
DEFAULT_PREFLIGHT_COST_USD = 0.10


class ImageGenerationError(RuntimeError):
    """Raised when a generation run cannot safely complete."""


class ImageGenerationConfig(BaseModel):
    """Application-side controls for one bounded generation run."""

    model_config = ConfigDict(extra="forbid", strict=True)

    model: StrictStr = DEFAULT_MODEL
    quality: StrictStr = DEFAULT_QUALITY
    size: StrictStr = DEFAULT_SIZE
    output_format: StrictStr = DEFAULT_OUTPUT_FORMAT
    n: StrictInt = Field(ge=1, le=1, default=1)
    timeout_seconds: StrictInt = Field(gt=0, default=DEFAULT_TIMEOUT_SECONDS)
    max_retries: StrictInt = Field(ge=0, le=0, default=DEFAULT_MAX_RETRIES)
    max_images: StrictInt = Field(gt=0, default=DEFAULT_MAX_IMAGES)
    budget_limit_usd: StrictFloat = Field(gt=0, default=DEFAULT_BUDGET_LIMIT_USD)
    preflight_cost_per_image_usd: StrictFloat = Field(
        gt=0, default=DEFAULT_PREFLIGHT_COST_USD
    )

    def settings_contract(self) -> ImageGenerationSettings:
        return ImageGenerationSettings(
            model=self.model,
            quality=self.quality,  # type: ignore[arg-type]
            size=self.size,
            output_format=self.output_format,  # type: ignore[arg-type]
            n=self.n,
            timeout_seconds=self.timeout_seconds,
            max_retries=self.max_retries,
        )


def extend_generation_prompt(prompt: ImagePrompt, identity: VisualIdentity) -> str:
    """Add fixed single-frame constraints without changing the planned prompt."""

    palette = ", ".join(identity.colour_palette)
    return (
        f"{prompt.planned_prompt} "
        f"Use the configured visual identity exactly, including its presenter, environment "
        f"and palette ({palette}). Render one single continuous cinematic frame from one "
        "camera perspective. No collage, no inset panels, no split screen, no captions, "
        "no labels and no other text."
    )


def _safe_usage(response: Any) -> dict[str, Any] | None:
    usage = getattr(response, "usage", None)
    if usage is None:
        return None
    if hasattr(usage, "model_dump"):
        return usage.model_dump()
    return None


def _usage_cost(usage: dict[str, Any] | None) -> float | None:
    if not usage:
        return None
    input_details = usage.get("input_tokens_details") or {}
    text_tokens = input_details.get("text_tokens", usage.get("input_tokens"))
    image_tokens = input_details.get("image_tokens", 0)
    output_tokens = usage.get("output_tokens")
    values = (text_tokens, image_tokens, output_tokens)
    if not all(isinstance(value, (int, float)) for value in values):
        return None
    return round(
        text_tokens * 5 / 1_000_000
        + image_tokens * 8 / 1_000_000
        + output_tokens * 30 / 1_000_000,
        8,
    )


def _normalize_image(raw: bytes, output_path: Path, output_format: str) -> tuple[str, tuple[int, int]]:
    try:
        with Image.open(io.BytesIO(raw)) as image:
            image.load()
            actual_format = image.format
            rgb = image.convert("RGB")
    except (OSError, UnidentifiedImageError) as error:
        raise ImageGenerationError("generated image could not be decoded") from error
    expected_format = output_format.upper()
    if actual_format != expected_format:
        raise ImageGenerationError(
            f"generated image format mismatch: expected {expected_format}, got {actual_format}"
        )
    target_width = 1536
    target_size = (target_width, round(target_width * 9 / 16))
    scale = min(target_size[0] / rgb.width, target_size[1] / rgb.height)
    resized_size = (round(rgb.width * scale), round(rgb.height * scale))
    resized = rgb.resize(resized_size, Image.Resampling.LANCZOS)
    canvas = Image.new("RGB", target_size, (255, 255, 255))
    offset = ((target_size[0] - resized.width) // 2, (target_size[1] - resized.height) // 2)
    canvas.paste(resized, offset)
    canvas.save(output_path, format=expected_format)
    return actual_format, target_size


def _write_evidence(path: Path, evidence: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(path.suffix + ".tmp")
    temporary.write_text(json.dumps(evidence, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    temporary.replace(path)


def _load_existing_manifest(path: Path) -> VisualAssetManifest | None:
    if not path.exists():
        return None
    try:
        return VisualAssetManifest.model_validate_json(path.read_text(encoding="utf-8"))
    except Exception as error:
        raise ImageGenerationError("existing manifest is invalid; refusing to overwrite it") from error


def _reusable_manifest(
    manifest: VisualAssetManifest | None,
    record: FinalOutputRecord,
    storyboard_sha256: str,
    prompts: ProjectImagePromptCollection,
    identity: VisualIdentity,
    settings: ImageGenerationSettings,
    storyboard_path: str | Path,
    project_root: Path,
) -> bool:
    if manifest is None or manifest.generation_settings != settings:
        return False
    if manifest.project_id != record.project_id or manifest.storyboard_sha256 != storyboard_sha256:
        return False
    try:
        validate_asset_manifest(project_root / "manifest.json", storyboard_path, project_root)
    except Exception:
        return False
    prompt_map = {prompt.scene_number: prompt for prompt in prompts.prompts}
    for asset in manifest.assets:
        prompt = prompt_map.get(asset.scene_number)
        if prompt is None or asset.planned_prompt != prompt.planned_prompt:
            return False
        if asset.generation_prompt != extend_generation_prompt(prompt, identity):
            return False
    return True


def generate_project_images(
    record: FinalOutputRecord,
    storyboard_sha256: str,
    storyboard_path: str | Path,
    identity: VisualIdentity,
    prompts: ProjectImagePromptCollection,
    project_root: str | Path,
    *,
    config: ImageGenerationConfig | None = None,
    live: bool = False,
    client_factory: Callable[..., Any] | None = None,
) -> dict[str, Any]:
    """Plan or execute one bounded image per storyboard scene.

    A manifest is published only after every generated or reused asset passes the
    existing validator. A failed run writes evidence but leaves no incomplete
    manifest.
    """

    config = config or ImageGenerationConfig()
    project_path = Path(project_root).resolve()
    settings = config.settings_contract()
    scene_count = len(record.scenes)
    if prompts.project_id != record.project_id:
        raise ImageGenerationError("prompt collection and storyboard project IDs do not match")
    if prompts.input_record_sha256 != storyboard_sha256:
        raise ImageGenerationError("prompt collection and storyboard hashes do not match")
    if len(prompts.prompts) != scene_count:
        raise ImageGenerationError("prompt collection does not cover every storyboard scene")
    if config.max_images < scene_count:
        raise ImageGenerationError(
            f"image count limit {config.max_images} is below required scene count {scene_count}"
        )
    planned_cost = round(scene_count * config.preflight_cost_per_image_usd, 8)
    if planned_cost > config.budget_limit_usd:
        raise ImageGenerationError("preflight image budget would be exceeded")

    manifest_path = project_path / "manifest.json"
    evidence_path = project_path / "evidence/image_generation.json"
    existing_manifest = _load_existing_manifest(manifest_path)
    if _reusable_manifest(
        existing_manifest,
        record,
        storyboard_sha256,
        prompts,
        identity,
        settings,
        storyboard_path,
        project_path,
    ):
        return {
            "status": "reused",
            "planned_images": scene_count,
            "generated_images": 0,
            "reused_images": scene_count,
            "estimated_cost_usd": 0.0,
            "manifest_path": str(manifest_path),
            "evidence_path": str(evidence_path),
        }

    if not live:
        return {
            "status": "dry_run",
            "planned_images": scene_count,
            "generated_images": 0,
            "reused_images": 0,
            "preflight_estimated_cost_usd": planned_cost,
            "budget_limit_usd": config.budget_limit_usd,
            "generation_settings": settings.model_dump(),
        }

    assets_path = project_path / "assets"
    assets_path.mkdir(parents=True, exist_ok=True)
    attempts: list[dict[str, Any]] = []
    generated_entries: list[AssetEntry] = []
    generated_cost = 0.0
    client = (client_factory or OpenAI)(
        max_retries=config.max_retries,
        timeout=float(config.timeout_seconds),
    )
    for prompt in prompts.prompts:
        target = assets_path / f"scene_{prompt.scene_number:03d}.png"
        if target.exists():
            raise ImageGenerationError(
                f"asset already exists and does not match a reusable generation run: {target}"
            )
        if generated_cost + config.preflight_cost_per_image_usd > config.budget_limit_usd:
            raise ImageGenerationError("generation stopped before the next request: budget limit")
        generation_prompt = extend_generation_prompt(prompt, identity)
        started = time.perf_counter()
        try:
            response = client.images.generate(
                model=config.model,
                prompt=generation_prompt,
                n=config.n,
                size=config.size,
                quality=config.quality,
                output_format=config.output_format,
                timeout=float(config.timeout_seconds),
            )
        except Exception as error:
            attempts.append({
                "scene_number": prompt.scene_number,
                "status": "failed",
                "duration_seconds": round(time.perf_counter() - started, 3),
                "error_type": type(error).__name__,
                "safe_error_message": "Image generation request failed.",
            })
            _write_evidence(evidence_path, {
                "project_id": record.project_id,
                "status": "failed",
                "termination_reason": "api_failure",
                "generation_settings": settings.model_dump(),
                "attempts": attempts,
            })
            raise ImageGenerationError("image generation request failed") from error
        duration = round(time.perf_counter() - started, 3)
        if not getattr(response, "data", None) or not response.data[0].b64_json:
            raise ImageGenerationError("image generation returned no image data")
        try:
            raw = base64.b64decode(response.data[0].b64_json)
            actual_format, dimensions = _normalize_image(raw, target, config.output_format)
        except Exception as error:
            _write_evidence(evidence_path, {
                "project_id": record.project_id,
                "status": "failed",
                "termination_reason": "invalid_image_data",
                "generation_settings": settings.model_dump(),
                "attempts": attempts,
            })
            if isinstance(error, ImageGenerationError):
                raise
            raise ImageGenerationError("generated image data was invalid") from error
        usage = _safe_usage(response)
        actual_cost = _usage_cost(usage)
        generated_cost += actual_cost if actual_cost is not None else config.preflight_cost_per_image_usd
        generated_entries.append(AssetEntry(
            scene_number=prompt.scene_number,
            path=f"assets/scene_{prompt.scene_number:03d}.png",
            provider="openai",
            provenance=f"OpenAI image generation; model={config.model}; output_format={config.output_format}",
            planned_prompt=prompt.planned_prompt,
            generation_prompt=generation_prompt,
            sha256=sha256_file(target),
            width=dimensions[0],
            height=dimensions[1],
            mime_type="image/png",
        ))
        attempts.append({
            "scene_number": prompt.scene_number,
            "status": "generated",
            "duration_seconds": duration,
            "generation_prompt": generation_prompt,
            "usage": usage,
            "estimated_cost_usd": actual_cost,
            "asset_sha256": generated_entries[-1].sha256,
            "asset_format": actual_format,
            "asset_dimensions": list(dimensions),
        })

    manifest = VisualAssetManifest(
        project_id=record.project_id,
        storyboard_sha256=storyboard_sha256,
        generation_settings=settings,
        assets=generated_entries,
    )
    temporary_manifest = project_path / ".manifest.generated.json"
    temporary_manifest.write_text(manifest.model_dump_json(indent=2), encoding="utf-8")
    try:
        validate_asset_manifest(temporary_manifest, storyboard_path, project_path)
        temporary_manifest.replace(manifest_path)
    except Exception as error:
        temporary_manifest.unlink(missing_ok=True)
        _write_evidence(evidence_path, {
            "project_id": record.project_id,
            "status": "failed",
            "termination_reason": "manifest_validation_failed",
            "generation_settings": settings.model_dump(),
            "attempts": attempts,
        })
        raise ImageGenerationError("generated assets did not produce a valid manifest") from error
    evidence = {
        "project_id": record.project_id,
        "status": "success",
        "termination_reason": "completed",
        "recorded_at": datetime.now(timezone.utc).isoformat().replace("+00:00", "Z"),
        "generation_settings": settings.model_dump(),
        "planned_images": scene_count,
        "generated_images": len(generated_entries),
        "preflight_estimated_cost_usd": planned_cost,
        "cumulative_estimated_cost_usd": round(generated_cost, 8),
        "budget_limit_usd": config.budget_limit_usd,
        "attempts": attempts,
        "manifest_sha256": sha256_file(manifest_path),
    }
    _write_evidence(evidence_path, evidence)
    return {"status": "success", "manifest_path": str(manifest_path), "evidence_path": str(evidence_path), **evidence}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Generate storyboard images with an explicit live flag.")
    parser.add_argument("storyboard")
    parser.add_argument("identity")
    parser.add_argument("prompts")
    parser.add_argument("project_root")
    parser.add_argument("--live", action="store_true", help="Make image-generation API requests")
    parser.add_argument("--max-images", type=int, default=DEFAULT_MAX_IMAGES)
    parser.add_argument("--budget-limit", type=float, default=DEFAULT_BUDGET_LIMIT_USD)
    args = parser.parse_args()
    record, digest = load_final_output_record(args.storyboard)
    identity = VisualIdentity.model_validate_json(Path(args.identity).read_text(encoding="utf-8"))
    prompts = ProjectImagePromptCollection.model_validate_json(Path(args.prompts).read_text(encoding="utf-8"))
    config = ImageGenerationConfig(max_images=args.max_images, budget_limit_usd=args.budget_limit)
    result = generate_project_images(
        record,
        digest,
        args.storyboard,
        identity,
        prompts,
        args.project_root,
        config=config,
        live=args.live,
    )
    print(json.dumps(result, indent=2, ensure_ascii=False))
