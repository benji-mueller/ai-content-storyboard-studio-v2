"""Bounded text-to-speech generation and measured narration timing."""

from __future__ import annotations

import argparse
import hashlib
import json
import math
import os
import subprocess
import tempfile
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable, Literal

from dotenv import load_dotenv
from openai import OpenAI
from pydantic import BaseModel, ConfigDict, Field, StrictFloat, StrictInt, StrictStr, field_validator

from ..output_validation import FinalOutputRecord
from ..production_validation import count_narration_words
from .prompts import load_final_output_record


DEFAULT_MODEL = "gpt-4o-mini-tts"
DEFAULT_VOICE = "marin"
DEFAULT_SPEED = 1.0
DEFAULT_TIMEOUT_SECONDS = 60
DEFAULT_MAX_REQUESTS = 6
DEFAULT_TARGET_WORDS_PER_MINUTE = 130.0
DEFAULT_NARRATION_RESERVE_FRACTION = 0.80
DEFAULT_PREFLIGHT_COST_PER_REQUEST_USD = 0.05
DEFAULT_INSTRUCTIONS = (
    "Speak in clear, friendly, natural educational English, suitable for media students "
    "aged 16–20. Use a confident but relaxed delivery. Speak only the supplied narration, "
    "without adding or omitting words."
)

TimingStatus = Literal["PASS", "RESERVE_EXCEEDED", "SCENE_EXCEEDED", "INVALID_AUDIO", "EMPTY_NARRATION"]


class AudioGenerationError(ValueError):
    """Raised when audio generation or validation cannot complete safely."""


class AudioGenerationConfig(BaseModel):
    """Validated settings for one bounded audio generation run."""

    model_config = ConfigDict(extra="forbid", strict=True, allow_inf_nan=False)

    model: StrictStr = DEFAULT_MODEL
    voice: StrictStr = DEFAULT_VOICE
    speed: StrictFloat = Field(default=DEFAULT_SPEED, gt=0, le=4)
    instructions: StrictStr = DEFAULT_INSTRUCTIONS
    timeout_seconds: StrictInt = Field(default=DEFAULT_TIMEOUT_SECONDS, gt=0)
    max_requests: StrictInt = Field(default=DEFAULT_MAX_REQUESTS, gt=0)
    max_retries: Literal[0] = 0
    target_words_per_minute: StrictFloat = Field(
        default=DEFAULT_TARGET_WORDS_PER_MINUTE, gt=0, le=300
    )
    narration_reserve_fraction: StrictFloat = Field(
        default=DEFAULT_NARRATION_RESERVE_FRACTION, gt=0, le=1
    )
    preflight_cost_per_request_usd: StrictFloat = Field(
        default=DEFAULT_PREFLIGHT_COST_PER_REQUEST_USD, gt=0
    )

    @field_validator("model", "voice", "instructions")
    @classmethod
    def required_text_must_not_be_empty(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("must not be empty")
        return value


class AudioAssetEntry(BaseModel):
    """One generated audio asset and its measured timing."""

    model_config = ConfigDict(extra="forbid", strict=True, allow_inf_nan=False)

    scene_number: StrictInt = Field(gt=0)
    narration: StrictStr
    narration_sha256: StrictStr
    path: StrictStr
    mime_type: Literal["audio/mpeg"]
    scene_duration_seconds: StrictFloat = Field(gt=0)
    word_count: StrictInt = Field(ge=0)
    estimated_duration_seconds: StrictFloat = Field(ge=0)
    measured_duration_seconds: StrictFloat = Field(gt=0)
    narration_budget_seconds: StrictFloat = Field(gt=0)
    remaining_visual_time_seconds: StrictFloat
    timing_status: Literal["PASS", "RESERVE_EXCEEDED", "SCENE_EXCEEDED"]
    audio_sha256: StrictStr
    generation_duration_seconds: StrictFloat = Field(ge=0)
    usage: dict[str, Any] | None = None
    estimated_cost_usd: StrictFloat | None = Field(default=None, ge=0)

    @field_validator("narration_sha256", "audio_sha256")
    @classmethod
    def valid_sha256(cls, value: str) -> str:
        if len(value) != 64 or any(character not in "0123456789abcdef" for character in value):
            raise ValueError("must be a lowercase SHA-256 digest")
        return value


class AudioManifest(BaseModel):
    """Complete manifest published only after every requested asset passes validation."""

    model_config = ConfigDict(extra="forbid", strict=True)

    project_id: StrictStr
    storyboard_sha256: StrictStr
    assets: list[AudioAssetEntry]
    generation_settings: AudioGenerationConfig
    ai_generated_disclosure: StrictStr
    production_ready: bool

    @field_validator("project_id")
    @classmethod
    def project_id_must_not_be_empty(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("project_id must not be empty")
        return value

    @field_validator("storyboard_sha256")
    @classmethod
    def storyboard_hash_must_be_valid(cls, value: str) -> str:
        if len(value) != 64 or any(character not in "0123456789abcdef" for character in value):
            raise ValueError("storyboard_sha256 must be a lowercase SHA-256 digest")
        return value

    @field_validator("assets")
    @classmethod
    def asset_scene_numbers_must_be_unique(cls, value: list[AudioAssetEntry]) -> list[AudioAssetEntry]:
        numbers = [asset.scene_number for asset in value]
        if len(numbers) != len(set(numbers)):
            raise ValueError("audio scene mappings must be unique")
        return value


def _sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as file:
        for chunk in iter(lambda: file.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _sha256_text(value: str) -> str:
    return hashlib.sha256(value.encode("utf-8")).hexdigest()


def _atomic_json_write(path: Path, payload: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(
        mode="w", encoding="utf-8", dir=path.parent, prefix=f".{path.name}.", delete=False
    ) as temporary:
        temporary.write(json.dumps(payload, indent=2, ensure_ascii=False) + "\n")
        temporary_path = Path(temporary.name)
    os.replace(temporary_path, path)


def _usage_from_response(response: Any) -> dict[str, Any] | None:
    usage = getattr(response, "usage", None)
    if usage is None:
        return None
    if hasattr(usage, "model_dump"):
        return usage.model_dump(mode="json")
    if isinstance(usage, dict):
        return dict(usage)
    return None


def _request_speech(
    client: Any,
    narration: str,
    output_path: Path,
    config: AudioGenerationConfig,
) -> dict[str, Any] | None:
    """Make the provider-specific request, isolated for future migration."""

    with client.audio.speech.with_streaming_response.create(
        model=config.model,
        voice=config.voice,
        input=narration,
        instructions=config.instructions,
        response_format="mp3",
        speed=config.speed,
        timeout=float(config.timeout_seconds),
    ) as response:
        response.stream_to_file(output_path)
        return _usage_from_response(response)


def _inspect_audio(path: Path) -> float:
    """Decode and measure an audio file using ffprobe and ffmpeg."""

    if not path.is_file() or path.stat().st_size == 0:
        raise AudioGenerationError("audio file is missing or empty")
    try:
        probe = subprocess.run(
            [
                "ffprobe", "-v", "error", "-select_streams", "a:0",
                "-show_entries", "stream=codec_type,duration",
                "-of", "json", str(path),
            ],
            capture_output=True,
            text=True,
            check=True,
        )
        data = json.loads(probe.stdout)
        streams = data.get("streams", [])
        if not streams or streams[0].get("codec_type") != "audio":
            raise AudioGenerationError("ffprobe found no readable audio stream")
        duration = float(streams[0].get("duration", "nan"))
        if not math.isfinite(duration) or duration <= 0:
            raise AudioGenerationError("audio duration is missing, nonfinite or nonpositive")
        subprocess.run(
            ["ffmpeg", "-v", "error", "-i", str(path), "-f", "null", "-"],
            capture_output=True,
            text=True,
            check=True,
        )
        return duration
    except AudioGenerationError:
        raise
    except (OSError, subprocess.SubprocessError, ValueError, json.JSONDecodeError) as error:
        raise AudioGenerationError(
            f"audio could not be decoded or measured: {type(error).__name__}"
        ) from error


def validate_audio_manifest(
    manifest: AudioManifest | str | Path,
    storyboard_path: str | Path,
    project_root: str | Path,
) -> AudioManifest:
    """Validate audio assets and timing metadata against a storyboard record."""

    try:
        if isinstance(manifest, AudioManifest):
            validated = manifest
        else:
            validated = AudioManifest.model_validate_json(
                Path(manifest).read_text(encoding="utf-8")
            )
        record, storyboard_hash = load_final_output_record(storyboard_path)
    except Exception as error:
        raise AudioGenerationError(f"invalid audio manifest or storyboard: {type(error).__name__}") from error

    project_path = Path(project_root).resolve()
    audio_root = (project_path / "audio").resolve()
    if validated.project_id != record.project_id:
        raise AudioGenerationError("audio manifest and storyboard project IDs do not match")
    if validated.storyboard_sha256 != storyboard_hash:
        raise AudioGenerationError("audio manifest and storyboard SHA-256 values do not match")

    scenes_by_number = {scene.scene_number: scene for scene in record.scenes}
    expected_numbers = {number for number, scene in scenes_by_number.items() if scene.narration.strip()}
    actual_numbers = {asset.scene_number for asset in validated.assets}
    if actual_numbers != expected_numbers or len(validated.assets) != len(expected_numbers):
        raise AudioGenerationError("audio manifest is incomplete or contains unexpected scenes")

    for asset in validated.assets:
        scene = scenes_by_number.get(asset.scene_number)
        if scene is None:
            raise AudioGenerationError(f"audio manifest contains unexpected scene {asset.scene_number}")
        if asset.narration != scene.narration:
            raise AudioGenerationError(f"audio narration mismatch for scene {asset.scene_number}")
        if asset.narration_sha256 != _sha256_text(scene.narration):
            raise AudioGenerationError(f"audio narration hash mismatch for scene {asset.scene_number}")
        candidate = Path(asset.path)
        if candidate.is_absolute() or ".." in candidate.parts:
            raise AudioGenerationError(f"unsafe audio asset path: {asset.path}")
        resolved = (project_path / candidate).resolve()
        try:
            resolved.relative_to(audio_root)
        except ValueError as error:
            raise AudioGenerationError(f"audio asset path escapes audio directory: {asset.path}") from error
        if not resolved.is_file():
            raise AudioGenerationError(f"audio asset is missing: {asset.path}")
        if _sha256_file(resolved) != asset.audio_sha256:
            raise AudioGenerationError(f"audio SHA-256 mismatch: {asset.path}")
        actual_duration = _inspect_audio(resolved)
        if not math.isclose(actual_duration, asset.measured_duration_seconds, abs_tol=0.01):
            raise AudioGenerationError(f"audio duration metadata mismatch: {asset.path}")
        word_count = count_narration_words(scene.narration)
        if asset.word_count != word_count:
            raise AudioGenerationError(f"audio word count mismatch for scene {asset.scene_number}")
        expected_scene_duration = float(scene.duration_seconds)
        expected_budget = expected_scene_duration * validated.generation_settings.narration_reserve_fraction
        expected_estimated = word_count / validated.generation_settings.target_words_per_minute * 60
        expected_status = _timing_status(actual_duration, expected_scene_duration, validated.generation_settings.narration_reserve_fraction)
        if not math.isclose(asset.scene_duration_seconds, expected_scene_duration, abs_tol=0.001):
            raise AudioGenerationError(f"audio scene duration metadata mismatch: {asset.path}")
        if not math.isclose(asset.narration_budget_seconds, expected_budget, abs_tol=0.001):
            raise AudioGenerationError(f"audio narration budget metadata mismatch: {asset.path}")
        if not math.isclose(asset.estimated_duration_seconds, expected_estimated, abs_tol=0.001):
            raise AudioGenerationError(f"audio estimated duration metadata mismatch: {asset.path}")
        if asset.timing_status != expected_status:
            raise AudioGenerationError(f"audio timing status mismatch: {asset.path}")
        if not math.isclose(
            asset.remaining_visual_time_seconds,
            expected_scene_duration - actual_duration,
            abs_tol=0.01,
        ):
            raise AudioGenerationError(f"audio remaining-time metadata mismatch: {asset.path}")

    expected_ready = all(asset.timing_status == "PASS" for asset in validated.assets)
    if validated.production_ready != expected_ready:
        raise AudioGenerationError("audio production_ready metadata is inconsistent")
    return validated


def _timing_status(measured: float, scene_duration: float, reserve: float) -> TimingStatus:
    if measured > scene_duration:
        return "SCENE_EXCEEDED"
    if measured > scene_duration * reserve:
        return "RESERVE_EXCEEDED"
    return "PASS"


def _safe_client(config: AudioGenerationConfig, dotenv_path: str | Path | None) -> Any:
    load_dotenv(dotenv_path=dotenv_path or (Path.cwd() / ".env"), override=False)
    api_key = os.getenv("OPENAI_API_KEY")
    if not api_key:
        raise AudioGenerationError("missing OPENAI_API_KEY")
    return OpenAI(
        api_key=api_key,
        max_retries=config.max_retries,
        timeout=float(config.timeout_seconds),
    )


def generate_project_audio(
    record: FinalOutputRecord,
    storyboard_sha256: str,
    project_root: str | Path,
    *,
    config: AudioGenerationConfig | None = None,
    live: bool = False,
    client_factory: Callable[..., Any] | None = None,
    dotenv_path: str | Path | None = None,
) -> dict[str, Any]:
    """Plan or generate one validated MP3 per nonempty scene narration."""

    validated_config = config or AudioGenerationConfig()
    project_path = Path(project_root)
    narrated_scenes = [scene for scene in record.scenes if scene.narration.strip()]
    empty_scenes = [scene.scene_number for scene in record.scenes if not scene.narration.strip()]
    if len(narrated_scenes) > validated_config.max_requests:
        raise AudioGenerationError(
            f"required audio requests ({len(narrated_scenes)}) exceed max_requests "
            f"({validated_config.max_requests})"
        )
    preflight_cost = len(narrated_scenes) * validated_config.preflight_cost_per_request_usd
    if not live:
        return {
            "status": "dry_run",
            "project_id": record.project_id,
            "planned_requests": len(narrated_scenes),
            "empty_narration_scenes": empty_scenes,
            "preflight_estimated_cost_usd": preflight_cost,
            "cost_basis": "application-side planning estimate per nonempty scene; not a billing cap",
            "generation_settings": validated_config.model_dump(mode="json"),
        }

    audio_dir = project_path / "audio"
    manifest_path = project_path / "audio_manifest.json"
    evidence_path = project_path / "evidence" / "audio_generation.json"
    if manifest_path.exists():
        raise AudioGenerationError("audio_manifest.json already exists; refusing to overwrite")
    audio_dir.mkdir(parents=True, exist_ok=True)
    for scene in narrated_scenes:
        if (audio_dir / f"scene_{scene.scene_number:03d}.mp3").exists():
            raise AudioGenerationError("an audio asset already exists; refusing to overwrite")

    attempts: list[dict[str, Any]] = []
    entries: list[AudioAssetEntry] = []
    try:
        if client_factory is None:
            client = _safe_client(validated_config, dotenv_path)
        else:
            client = client_factory(
                max_retries=validated_config.max_retries,
                timeout=float(validated_config.timeout_seconds),
            )
        for scene in narrated_scenes:
            final_path = audio_dir / f"scene_{scene.scene_number:03d}.mp3"
            with tempfile.NamedTemporaryFile(dir=audio_dir, suffix=".mp3", delete=False) as temporary:
                temporary_path = Path(temporary.name)
            started = time.perf_counter()
            try:
                usage = _request_speech(client, scene.narration, temporary_path, validated_config)
                generation_duration = time.perf_counter() - started
                measured_duration = _inspect_audio(temporary_path)
                os.replace(temporary_path, final_path)
                word_count = count_narration_words(scene.narration)
                estimated_duration = word_count / validated_config.target_words_per_minute * 60
                timing_status = _timing_status(
                    measured_duration,
                    float(scene.duration_seconds),
                    validated_config.narration_reserve_fraction,
                )
                entries.append(AudioAssetEntry(
                    scene_number=scene.scene_number,
                    narration=scene.narration,
                    narration_sha256=_sha256_text(scene.narration),
                    path=f"audio/scene_{scene.scene_number:03d}.mp3",
                    mime_type="audio/mpeg",
                    scene_duration_seconds=float(scene.duration_seconds),
                    word_count=word_count,
                    estimated_duration_seconds=estimated_duration,
                    measured_duration_seconds=measured_duration,
                    narration_budget_seconds=float(scene.duration_seconds) * validated_config.narration_reserve_fraction,
                    remaining_visual_time_seconds=float(scene.duration_seconds) - measured_duration,
                    timing_status=timing_status,
                    audio_sha256=_sha256_file(final_path),
                    generation_duration_seconds=generation_duration,
                    usage=usage,
                    estimated_cost_usd=None,
                ))
                attempts.append({"scene_number": scene.scene_number, "status": "generated", "timing_status": timing_status})
            except Exception as error:
                if temporary_path.exists():
                    temporary_path.unlink()
                attempts.append({
                    "scene_number": scene.scene_number,
                    "status": "failed",
                    "error_type": type(error).__name__,
                    "message": str(error),
                })
                raise AudioGenerationError(
                    f"scene {scene.scene_number} audio generation failed: {type(error).__name__}: {error}"
                ) from error

        manifest = AudioManifest(
            project_id=record.project_id,
            storyboard_sha256=storyboard_sha256,
            assets=entries,
            generation_settings=validated_config,
            ai_generated_disclosure="Audio narration was generated by an AI text-to-speech model and requires human review.",
            production_ready=all(entry.timing_status == "PASS" for entry in entries),
        )
        _atomic_json_write(manifest_path, manifest.model_dump(mode="json"))
        evidence = {
            "project_id": record.project_id,
            "status": "success",
            "storyboard_sha256": storyboard_sha256,
            "generation_settings": validated_config.model_dump(mode="json"),
            "planned_requests": len(narrated_scenes),
            "completed_requests": len(entries),
            "empty_narration_scenes": empty_scenes,
            "preflight_estimated_cost_usd": preflight_cost,
            "cost_basis": "application-side planning estimate per nonempty scene; not a billing cap",
            "attempts": attempts,
            "assets": [entry.model_dump(mode="json") for entry in entries],
            "production_ready": manifest.production_ready,
            "preview_status": "production_ready" if manifest.production_ready else "draft_preview",
            "manifest_published": True,
            "manifest_path": str(manifest_path),
            "evidence_path": str(evidence_path),
            "recorded_at": datetime.now(timezone.utc).isoformat(),
        }
        _atomic_json_write(evidence_path, evidence)
        return evidence
    except Exception as error:
        _atomic_json_write(evidence_path, {
            "project_id": record.project_id,
            "status": "failed",
            "storyboard_sha256": storyboard_sha256,
            "generation_settings": validated_config.model_dump(mode="json"),
            "planned_requests": len(narrated_scenes),
            "completed_requests": len(entries),
            "empty_narration_scenes": empty_scenes,
            "preflight_estimated_cost_usd": preflight_cost,
            "cost_basis": "application-side planning estimate per nonempty scene; not a billing cap",
            "attempts": attempts,
            "manifest_published": False,
            "error_type": type(error).__name__,
            "error": str(error),
            "recorded_at": datetime.now(timezone.utc).isoformat(),
        })
        if isinstance(error, AudioGenerationError):
            raise
        raise AudioGenerationError(str(error)) from error


def generate_project_audio_from_file(
    storyboard_path: str | Path,
    project_root: str | Path,
    **kwargs: Any,
) -> dict[str, Any]:
    record, digest = load_final_output_record(storyboard_path)
    return generate_project_audio(record, digest, project_root, **kwargs)


def main() -> int:
    parser = argparse.ArgumentParser(description="Generate measured storyboard narration audio.")
    parser.add_argument("storyboard", help="Validated FinalOutputRecord JSON")
    parser.add_argument("project_root", help="Project-specific media directory")
    parser.add_argument("--live", action="store_true", help="Make bounded live TTS requests")
    parser.add_argument("--model", default=DEFAULT_MODEL)
    parser.add_argument("--voice", default=DEFAULT_VOICE)
    parser.add_argument("--speed", type=float, default=DEFAULT_SPEED)
    parser.add_argument("--timeout", type=int, default=DEFAULT_TIMEOUT_SECONDS)
    parser.add_argument("--max-requests", type=int, default=DEFAULT_MAX_REQUESTS)
    args = parser.parse_args()
    config = AudioGenerationConfig(
        model=args.model,
        voice=args.voice,
        speed=args.speed,
        timeout_seconds=args.timeout,
        max_requests=args.max_requests,
    )
    try:
        result = generate_project_audio_from_file(
            args.storyboard, args.project_root, config=config, live=args.live
        )
    except Exception as error:
        print(f"Audio generation failed: {type(error).__name__}: {error}")
        return 1
    print(json.dumps(result, indent=2, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
