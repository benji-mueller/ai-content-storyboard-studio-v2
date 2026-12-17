"""Offline tests for automatic and manual visual identity generation."""

import json
from pathlib import Path
from types import SimpleNamespace

import pytest

from src.input_validation import load_input_file
from src.media.contracts import ProjectImagePromptCollection, VisualIdentity
from src.media.prompts import load_final_output_record
from src.media.visual_identity_generation import (
    VisualIdentityGenerationError,
    generate_visual_identity,
    use_manual_visual_identity,
)


ROOT = Path(__file__).parents[1]
PROJECT = ROOT / "media_production/CREATIVE-006"
INPUT_PATH = ROOT / "experiments/creative_storyboards/06_beginner_targeted_correction.json"
RECORD_PATH = ROOT / "evidence/runs/CREATIVE-006-20261217T154401825860Z-f4bc8716/04_output_record.json"
INPUT = load_input_file(INPUT_PATH)
RECORD, RECORD_HASH = load_final_output_record(RECORD_PATH)


def identity(style: str = "clean editorial illustration") -> VisualIdentity:
    return VisualIdentity(
        illustration_style=style,
        presenter= {
            "identity": "consistent adult presenter",
            "appearance": "friendly and approachable",
            "clothing": "simple neutral clothing",
        },
        camera="the subject shown in the storyboard",
        environment="a bright, uncluttered studio",
        lighting="soft even lighting",
        colour_palette=["black", "white", "graphite grey"],
        aspect_ratio="16:9",
        consistency_requirements=["keep the visual identity consistent across scenes"],
        negative_constraints=["no embedded captions", "no borders", "no labels"],
    )


class FakeCompletions:
    def __init__(self, parsed=None, error=None, model="mock-text"):
        self.parsed = parsed
        self.error = error
        self.model = model
        self.calls = []

    def parse(self, **kwargs):
        self.calls.append(kwargs)
        if self.error:
            raise self.error
        return SimpleNamespace(
            model=self.model,
            choices=[SimpleNamespace(message=SimpleNamespace(parsed=self.parsed))],
            usage=SimpleNamespace(prompt_tokens=40, completion_tokens=90, total_tokens=130),
        )


class FakeClient:
    def __init__(self, completions: FakeCompletions):
        self.chat = SimpleNamespace(completions=completions)


def test_dry_run_makes_no_request_or_file_changes(tmp_path: Path) -> None:
    called = False

    def factory(**_):
        nonlocal called
        called = True
        raise AssertionError("dry-run must not construct a client")

    result = generate_visual_identity(
        INPUT, RECORD, RECORD_HASH, tmp_path, live=False, client_factory=factory
    )
    assert result["status"] == "dry_run"
    assert result["planned_request_count"] == 1
    assert called is False
    assert list(tmp_path.iterdir()) == []


def test_successful_identity_generation_validates_and_builds_prompts(tmp_path: Path) -> None:
    completion = FakeCompletions(parsed=identity())
    result = generate_visual_identity(
        INPUT, RECORD, RECORD_HASH, tmp_path, live=True, model="mock-text",
        client_factory=lambda **_: FakeClient(completion),
    )
    assert result["status"] == "success"
    assert result["actual_returned_model"] == "mock-text"
    assert completion.calls[0]["response_format"] is VisualIdentity
    saved = VisualIdentity.model_validate_json(
        (tmp_path / "visual_identity.json").read_text(encoding="utf-8")
    )
    prompts = ProjectImagePromptCollection.model_validate_json(
        (tmp_path / "image_prompts.json").read_text(encoding="utf-8")
    )
    assert saved.illustration_style == "clean editorial illustration"
    assert len(prompts.prompts) == len(RECORD.scenes)
    assert prompts.prompts[0].visual_direction == RECORD.scenes[0].visual_direction
    evidence = json.loads((tmp_path / "evidence/visual_identity_generation.json").read_text())
    assert evidence["request_count"] == 1
    assert evidence["usage"]["total_tokens"] == 130


def test_different_brief_is_forwarded_as_data(tmp_path: Path) -> None:
    altered = INPUT.model_copy(
        update={"creative_brief": INPUT.creative_brief.model_copy(update={
            "visual_style": "bold flat geometric illustration",
            "target_audience": "young children",
        })}
    )
    completion = FakeCompletions(parsed=identity("bold flat geometric illustration"))
    generate_visual_identity(
        altered, RECORD, RECORD_HASH, tmp_path, live=True, model="mock-text",
        client_factory=lambda **_: FakeClient(completion),
    )
    user_message = completion.calls[0]["messages"][1]["content"]
    assert "bold flat geometric illustration" in user_message
    assert "young children" in user_message


def test_invalid_structured_identity_stops_without_prompt_artifact(tmp_path: Path) -> None:
    completion = FakeCompletions(parsed={"not": "a visual identity"})
    with pytest.raises(VisualIdentityGenerationError, match="invalid visual identity"):
        generate_visual_identity(
            INPUT, RECORD, RECORD_HASH, tmp_path, live=True, model="mock-text",
            client_factory=lambda **_: FakeClient(completion),
        )
    assert not (tmp_path / "visual_identity.json").exists()
    assert not (tmp_path / "image_prompts.json").exists()


def test_text_model_failure_stops_and_records_safe_evidence(tmp_path: Path) -> None:
    completion = FakeCompletions(error=RuntimeError("synthetic failure"))
    with pytest.raises(VisualIdentityGenerationError, match="request failed"):
        generate_visual_identity(
            INPUT, RECORD, RECORD_HASH, tmp_path, live=True, model="mock-text",
            client_factory=lambda **_: FakeClient(completion),
        )
    evidence = json.loads((tmp_path / "evidence/visual_identity_generation.json").read_text())
    assert evidence["status"] == "failed"
    assert "synthetic failure" not in json.dumps(evidence)


def test_manual_identity_is_supported_without_api_call(tmp_path: Path) -> None:
    result = use_manual_visual_identity(identity(), RECORD, RECORD_HASH, tmp_path)
    assert result["status"] == "manual_identity"
    assert (tmp_path / "visual_identity.json").exists()
    assert (tmp_path / "image_prompts.json").exists()


def test_existing_project_files_are_not_overwritten(tmp_path: Path) -> None:
    (tmp_path / "visual_identity.json").write_text("existing", encoding="utf-8")
    with pytest.raises(VisualIdentityGenerationError, match="overwrite"):
        use_manual_visual_identity(identity(), RECORD, RECORD_HASH, tmp_path)
    assert (tmp_path / "visual_identity.json").read_text() == "existing"
