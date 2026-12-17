"""Offline tests for media contracts and deterministic image prompts."""

import hashlib
import json
from pathlib import Path

import pytest
from pydantic import ValidationError

from src.media.contracts import VisualIdentity
from src.media.prompts import (
    build_project_image_prompts,
    load_final_output_record,
)


ROOT = Path(__file__).parents[1]
RECORD_PATH = ROOT / "evidence/runs/CREATIVE-006-20261217T154401825860Z-f4bc8716/04_output_record.json"
IDENTITY_PATH = ROOT / "media_production/CREATIVE-006/visual_identity.json"


def load_identity() -> VisualIdentity:
    return VisualIdentity.model_validate_json(IDENTITY_PATH.read_text(encoding="utf-8"))


def test_valid_visual_identity_and_asset_contract_fields() -> None:
    identity = load_identity()
    assert identity.aspect_ratio == "16:9"
    assert "graphite" in identity.illustration_style
    assert "tied-back hair" in identity.presenter.appearance


def test_invalid_visual_identity_rejects_extra_and_missing_values() -> None:
    data = json.loads(IDENTITY_PATH.read_text(encoding="utf-8"))
    data["unexpected"] = True
    with pytest.raises(ValidationError):
        VisualIdentity.model_validate(data)

    del data["unexpected"]
    data["aspect_ratio"] = "4:3"
    with pytest.raises(ValidationError):
        VisualIdentity.model_validate(data)


def test_prompt_generation_is_deterministic_and_complete() -> None:
    record, digest = load_final_output_record(RECORD_PATH)
    identity = load_identity()
    first = build_project_image_prompts(record, identity, digest)
    second = build_project_image_prompts(record, identity, digest)
    assert first.model_dump() == second.model_dump()
    assert first.project_id == "CREATIVE-006"
    assert len(first.prompts) == 6
    assert [p.scene_number for p in first.prompts] == [1, 2, 3, 4, 5, 6]
    assert all(p.generation_prompt is None for p in first.prompts)


def test_prompts_preserve_visual_direction_verbatim_and_include_identity() -> None:
    record, digest = load_final_output_record(RECORD_PATH)
    collection = build_project_image_prompts(record, load_identity(), digest)
    for scene, prompt in zip(record.scenes, collection.prompts):
        assert prompt.visual_direction == scene.visual_direction
        assert f"Scene direction (preserve verbatim): {scene.visual_direction}" in prompt.planned_prompt
        assert "professional black-and-white graphite pencil illustration" in prompt.planned_prompt
        assert "Sony Alpha 7R III with zoom lens" in prompt.planned_prompt
        assert "no embedded captions" in prompt.planned_prompt


def test_invalid_final_output_record_is_rejected(tmp_path: Path) -> None:
    raw = json.loads(RECORD_PATH.read_text(encoding="utf-8"))
    raw["scenes"][0]["duration_seconds"] = "8"
    invalid_path = tmp_path / "invalid.json"
    invalid_path.write_text(json.dumps(raw), encoding="utf-8")
    with pytest.raises(ValidationError):
        load_final_output_record(invalid_path)


def test_input_record_is_unchanged() -> None:
    before = RECORD_PATH.read_bytes()
    load_final_output_record(RECORD_PATH)
    after = RECORD_PATH.read_bytes()
    assert before == after
    assert hashlib.sha256(after).hexdigest()
