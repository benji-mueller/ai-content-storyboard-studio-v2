"""Focused offline tests for measured storyboard narration audio."""

import json
import subprocess
from pathlib import Path
from types import SimpleNamespace

import pytest

from src.media.audio import (
    AudioGenerationConfig,
    AudioGenerationError,
    _timing_status,
    generate_project_audio,
)
from src.media.prompts import load_final_output_record


ROOT = Path(__file__).parents[1]
RECORD_PATH = ROOT / "evidence/runs/CREATIVE-008-20261217T174258998695Z-b5d67d0e/04_output_record.json"
RECORD, RECORD_HASH = load_final_output_record(RECORD_PATH)


def make_mp3(path: Path, duration: float = 0.4) -> None:
    subprocess.run(
        ["ffmpeg", "-v", "error", "-f", "lavfi", "-i", f"sine=frequency=440:duration={duration}", "-y", str(path)],
        check=True,
        capture_output=True,
    )


class FakeStreamingResponse:
    def __init__(self, audio_path: Path) -> None:
        self.audio_path = audio_path
        self.usage = None

    def __enter__(self):
        return self

    def __exit__(self, *_):
        return None

    def stream_to_file(self, output_path: Path) -> None:
        output_path.write_bytes(self.audio_path.read_bytes())


class FakeSpeech:
    def __init__(self, audio_path: Path, error: Exception | None = None) -> None:
        self.audio_path = audio_path
        self.error = error
        self.calls: list[dict] = []
        self.with_streaming_response = self

    def create(self, **kwargs):
        self.calls.append(kwargs)
        if self.error:
            raise self.error
        return FakeStreamingResponse(self.audio_path)


class FakeClient:
    def __init__(self, speech: FakeSpeech) -> None:
        self.audio = SimpleNamespace(speech=speech)


def config(**overrides) -> AudioGenerationConfig:
    return AudioGenerationConfig(**overrides)


def test_config_defaults_and_strict_values() -> None:
    settings = config()
    assert settings.model == "gpt-4o-mini-tts"
    assert settings.voice == "marin"
    assert settings.max_retries == 0
    with pytest.raises(ValueError):
        config(speed="1.0")
    with pytest.raises(ValueError):
        config(speed=float("nan"))


def test_dry_run_plans_nonempty_scenes_without_client_or_files(tmp_path: Path) -> None:
    result = generate_project_audio(RECORD, RECORD_HASH, tmp_path, config=config(), live=False)
    assert result["status"] == "dry_run"
    assert result["planned_requests"] == 6
    assert result["preflight_estimated_cost_usd"] == pytest.approx(0.30)
    assert not (tmp_path / "audio_manifest.json").exists()


def test_successful_generation_writes_manifest_and_measures_audio(tmp_path: Path) -> None:
    fixture = tmp_path / "fixture.mp3"
    make_mp3(fixture)
    speech = FakeSpeech(fixture)
    result = generate_project_audio(
        RECORD, RECORD_HASH, tmp_path, config=config(), live=True,
        client_factory=lambda **_: FakeClient(speech),
    )
    assert result["status"] == "success"
    assert len(speech.calls) == 6
    assert all(call["response_format"] == "mp3" for call in speech.calls)
    manifest = json.loads((tmp_path / "audio_manifest.json").read_text())
    assert len(manifest["assets"]) == 6
    assert manifest["assets"][0]["timing_status"] == "PASS"
    assert manifest["production_ready"] is True
    assert manifest["assets"][0]["narration"] == RECORD.scenes[0].narration
    assert (tmp_path / "audio/scene_001.mp3").exists()


def test_empty_narration_skips_api_request(tmp_path: Path) -> None:
    data = RECORD.model_dump(mode="json")
    data["scenes"][0]["narration"] = ""
    altered = type(RECORD).model_validate(data)
    fixture = tmp_path / "fixture.mp3"
    make_mp3(fixture)
    speech = FakeSpeech(fixture)
    result = generate_project_audio(
        altered, RECORD_HASH, tmp_path, config=config(), live=True,
        client_factory=lambda **_: FakeClient(speech),
    )
    assert result["empty_narration_scenes"] == [1]
    assert len(speech.calls) == 5
    assert not (tmp_path / "audio/scene_001.mp3").exists()


def test_request_failure_preserves_failure_evidence_without_manifest(tmp_path: Path) -> None:
    speech = FakeSpeech(tmp_path / "unused.mp3", error=RuntimeError("synthetic provider failure"))
    with pytest.raises(AudioGenerationError, match="scene 1 audio generation failed"):
        generate_project_audio(
            RECORD, RECORD_HASH, tmp_path, config=config(), live=True,
            client_factory=lambda **_: FakeClient(speech),
        )
    evidence = json.loads((tmp_path / "evidence/audio_generation.json").read_text())
    assert evidence["status"] == "failed"
    assert evidence["manifest_published"] is False
    assert not (tmp_path / "audio_manifest.json").exists()


def test_invalid_audio_is_rejected(tmp_path: Path) -> None:
    invalid = tmp_path / "invalid.mp3"
    invalid.write_bytes(b"not audio")
    speech = FakeSpeech(invalid)
    with pytest.raises(AudioGenerationError, match="audio generation failed"):
        generate_project_audio(
            RECORD, RECORD_HASH, tmp_path, config=config(), live=True,
            client_factory=lambda **_: FakeClient(speech),
        )
    assert not (tmp_path / "audio_manifest.json").exists()


def test_request_limit_blocks_before_client(tmp_path: Path) -> None:
    with pytest.raises(AudioGenerationError, match="exceed max_requests"):
        generate_project_audio(
            RECORD, RECORD_HASH, tmp_path, config=config(max_requests=5), live=True,
            client_factory=lambda **_: pytest.fail("client must not be constructed"),
        )


def test_timing_status_distinguishes_reserve_and_scene_limits() -> None:
    assert _timing_status(6.4, 8.0, 0.8) == "PASS"
    assert _timing_status(6.41, 8.0, 0.8) == "RESERVE_EXCEEDED"
    assert _timing_status(8.01, 8.0, 0.8) == "SCENE_EXCEEDED"


def test_existing_manifest_is_never_overwritten(tmp_path: Path) -> None:
    (tmp_path / "audio_manifest.json").write_text("original", encoding="utf-8")
    with pytest.raises(AudioGenerationError, match="refusing to overwrite"):
        generate_project_audio(RECORD, RECORD_HASH, tmp_path, config=config(), live=True)
    assert (tmp_path / "audio_manifest.json").read_text() == "original"
