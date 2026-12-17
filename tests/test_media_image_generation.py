"""Offline tests for bounded image generation using mocked API responses."""

import base64
import io
import json
from pathlib import Path
from types import SimpleNamespace

import pytest
from PIL import Image

from src.media.assets import validate_asset_manifest
from src.media.contracts import ProjectImagePromptCollection, VisualIdentity
from src.media.image_generation import (
    ImageGenerationConfig,
    ImageGenerationError,
    generate_project_images,
)
from src.media.prompts import load_final_output_record


ROOT = Path(__file__).parents[1]
PROJECT = ROOT / "media_production/CREATIVE-006"
RECORD = ROOT / "evidence/runs/CREATIVE-006-20261217T154401825860Z-f4bc8716/04_output_record.json"
IDENTITY = VisualIdentity.model_validate_json(
    (PROJECT / "visual_identity.json").read_text(encoding="utf-8")
)
RECORD_MODEL, RECORD_HASH = load_final_output_record(RECORD)
PROMPTS = ProjectImagePromptCollection.model_validate_json(
    (PROJECT / "image_prompts.json").read_text(encoding="utf-8")
)


def png_bytes(color=(240, 240, 240)) -> bytes:
    image = Image.new("RGB", (1536, 1024), color)
    stream = io.BytesIO()
    image.save(stream, format="PNG")
    return stream.getvalue()


class Usage:
    def model_dump(self) -> dict:
        return {
            "input_tokens": 49,
            "input_tokens_details": {"text_tokens": 49, "image_tokens": 0},
            "output_tokens": 664,
            "total_tokens": 713,
        }


class FakeImages:
    def __init__(self, payload: bytes | None = None, error: Exception | None = None, distinct: bool = False) -> None:
        self.payload = payload
        self.error = error
        self.distinct = distinct
        self.index = 0
        self.calls: list[dict] = []

    def generate(self, **kwargs):
        self.calls.append(kwargs)
        if self.error:
            raise self.error
        payload = self.payload
        if self.distinct:
            payload = png_bytes((240, 240 - self.index * 10, 240))
            self.index += 1
        return SimpleNamespace(
            model="gpt-image-2.6-flare",
            data=[SimpleNamespace(b64_json=base64.b64encode(payload or b"").decode())],
            usage=Usage(),
        )


class FakeClient:
    def __init__(self, images: FakeImages) -> None:
        self.images = images


def run_config(**overrides) -> ImageGenerationConfig:
    return ImageGenerationConfig(**overrides)


def test_successful_generation_creates_compatible_manifest(tmp_path: Path) -> None:
    fake_images = FakeImages(distinct=True)
    result = generate_project_images(
        RECORD_MODEL, RECORD_HASH, RECORD, IDENTITY, PROMPTS, tmp_path,
        config=run_config(), live=True,
        client_factory=lambda **_: FakeClient(fake_images),
    )
    assert result["status"] == "success"
    assert len(fake_images.calls) == 6
    assert all("response_format" not in call for call in fake_images.calls)
    assert all("single continuous cinematic frame" in call["prompt"] for call in fake_images.calls)
    manifest = validate_asset_manifest(tmp_path / "manifest.json", RECORD, tmp_path)
    assert manifest.generation_settings.model == "gpt-image-2.6-flare"
    assert all(asset.provider == "openai" for asset in manifest.assets)
    assert all(asset.generation_prompt for asset in manifest.assets)


def test_invalid_image_data_writes_partial_evidence_without_manifest(tmp_path: Path) -> None:
    fake_images = FakeImages(b"not-image")
    with pytest.raises(ImageGenerationError, match="could not be decoded"):
        generate_project_images(
            RECORD_MODEL, RECORD_HASH, RECORD, IDENTITY, PROMPTS, tmp_path,
            config=run_config(), live=True,
            client_factory=lambda **_: FakeClient(fake_images),
        )
    assert not (tmp_path / "manifest.json").exists()
    evidence = json.loads((tmp_path / "evidence/image_generation.json").read_text())
    assert evidence["status"] == "failed"


def test_api_failure_stops_without_retry_or_manifest(tmp_path: Path) -> None:
    fake_images = FakeImages(error=RuntimeError("synthetic API failure"))
    with pytest.raises(ImageGenerationError, match="request failed"):
        generate_project_images(
            RECORD_MODEL, RECORD_HASH, RECORD, IDENTITY, PROMPTS, tmp_path,
            config=run_config(), live=True,
            client_factory=lambda **_: FakeClient(fake_images),
        )
    assert len(fake_images.calls) == 1
    assert not (tmp_path / "manifest.json").exists()


def test_budget_limit_blocks_before_client_or_request(tmp_path: Path) -> None:
    called = False

    def factory(**_):
        nonlocal called
        called = True
        raise AssertionError("client must not be constructed")

    with pytest.raises(ImageGenerationError, match="budget"):
        generate_project_images(
            RECORD_MODEL, RECORD_HASH, RECORD, IDENTITY, PROMPTS, tmp_path,
            config=run_config(budget_limit_usd=0.50), live=True,
            client_factory=factory,
        )
    assert not called


def test_image_count_limit_blocks_incomplete_project(tmp_path: Path) -> None:
    with pytest.raises(ImageGenerationError, match="below required scene count"):
        generate_project_images(
            RECORD_MODEL, RECORD_HASH, RECORD, IDENTITY, PROMPTS, tmp_path,
            config=run_config(max_images=5), live=True,
            client_factory=lambda **_: pytest.fail("no client expected"),
        )


def test_dry_run_does_not_construct_client_or_write_manifest(tmp_path: Path) -> None:
    result = generate_project_images(
        RECORD_MODEL, RECORD_HASH, RECORD, IDENTITY, PROMPTS, tmp_path,
        config=run_config(), live=False,
        client_factory=lambda **_: pytest.fail("dry run must not construct client"),
    )
    assert result["status"] == "dry_run"
    assert result["planned_images"] == 6
    assert result["preflight_estimated_cost_usd"] == 0.6
    assert not (tmp_path / "manifest.json").exists()


def test_matching_existing_assets_are_reused_without_api_calls(tmp_path: Path) -> None:
    first_images = FakeImages(distinct=True)
    generate_project_images(
        RECORD_MODEL, RECORD_HASH, RECORD, IDENTITY, PROMPTS, tmp_path,
        config=run_config(), live=True,
        client_factory=lambda **_: FakeClient(first_images),
    )
    second = generate_project_images(
        RECORD_MODEL, RECORD_HASH, RECORD, IDENTITY, PROMPTS, tmp_path,
        config=run_config(), live=True,
        client_factory=lambda **_: pytest.fail("matching assets must be reused"),
    )
    assert second["status"] == "reused"
    assert second["reused_images"] == 6
