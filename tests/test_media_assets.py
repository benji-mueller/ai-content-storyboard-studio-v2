"""Focused offline tests for visual asset extraction outputs and validation."""

import copy
import hashlib
import json
import shutil
from pathlib import Path

import pytest
from PIL import Image

from src.media.assets import AssetValidationError, validate_asset_manifest


ROOT = Path(__file__).parents[1]
PROJECT = ROOT / "media_production/CREATIVE-006"
RECORD = ROOT / "evidence/runs/CREATIVE-006-20261217T154401825860Z-f4bc8716/04_output_record.json"


def test_real_creative_006_manifest_validates() -> None:
    manifest = validate_asset_manifest(PROJECT / "manifest.json", RECORD, PROJECT)
    assert manifest.project_id == "CREATIVE-006"
    assert len(manifest.assets) == 6
    assert all(asset.generation_prompt is None for asset in manifest.assets)


def test_manifest_validation_accepts_individual_images_without_composite(tmp_path: Path) -> None:
    project = tmp_path / "project"
    shutil.copytree(PROJECT / "assets", project / "assets")
    shutil.copy(RECORD, project / "record.json")
    shutil.copy(PROJECT / "manifest.json", project / "manifest.json")
    validate_asset_manifest(project / "manifest.json", project / "record.json", project)


def load_manifest() -> dict:
    return json.loads((PROJECT / "manifest.json").read_text(encoding="utf-8"))


def write_case(tmp_path: Path, mutate_manifest=None, mutate_assets=None) -> tuple[Path, Path, Path]:
    project = tmp_path / "project"
    shutil.copytree(PROJECT / "assets", project / "assets")
    shutil.copy(RECORD, project / "record.json")
    manifest = load_manifest()
    if mutate_manifest:
        mutate_manifest(manifest)
    (project / "manifest.json").write_text(json.dumps(manifest), encoding="utf-8")
    if mutate_assets:
        mutate_assets(project / "assets")
    return project / "manifest.json", project / "record.json", project


def assert_invalid(case) -> None:
    with pytest.raises(AssetValidationError):
        validate_asset_manifest(*case)


def test_missing_image(tmp_path: Path) -> None:
    case = write_case(tmp_path, mutate_assets=lambda assets: (assets / "scene_001.png").unlink())
    assert_invalid(case)


def test_corrupted_image(tmp_path: Path) -> None:
    def corrupt(assets: Path) -> None:
        (assets / "scene_001.png").write_bytes(b"not an image")
    assert_invalid(write_case(tmp_path, mutate_assets=corrupt))


def test_duplicate_mapping(tmp_path: Path) -> None:
    def duplicate(manifest: dict) -> None:
        manifest["assets"][1]["scene_number"] = 1
    assert_invalid(write_case(tmp_path, mutate_manifest=duplicate))


def test_incorrect_project_id(tmp_path: Path) -> None:
    assert_invalid(write_case(tmp_path, mutate_manifest=lambda m: m.update(project_id="OTHER")))


def test_incorrect_input_hash(tmp_path: Path) -> None:
    assert_invalid(write_case(tmp_path, mutate_manifest=lambda m: m.update(storyboard_sha256="0" * 64)))


def test_incorrect_asset_hash(tmp_path: Path) -> None:
    def mutate(manifest: dict) -> None:
        manifest["assets"][0]["sha256"] = "0" * 64
    assert_invalid(write_case(tmp_path, mutate_manifest=mutate))


def test_unsafe_path(tmp_path: Path) -> None:
    def mutate(manifest: dict) -> None:
        manifest["assets"][0]["path"] = "../outside.png"
    assert_invalid(write_case(tmp_path, mutate_manifest=mutate))


def test_incorrect_dimensions(tmp_path: Path) -> None:
    def mutate(manifest: dict) -> None:
        manifest["assets"][0]["width"] = 100
    assert_invalid(write_case(tmp_path, mutate_manifest=mutate))


def test_invalid_aspect_ratio(tmp_path: Path) -> None:
    def make_wide(assets: Path) -> None:
        image = Image.new("RGB", (500, 324), "white")
        image.save(assets / "scene_001.png")
    assert_invalid(write_case(tmp_path, mutate_assets=make_wide))
