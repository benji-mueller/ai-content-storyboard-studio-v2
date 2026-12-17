"""Offline tests for the unified multimedia pipeline."""

import json
import shutil
from pathlib import Path

import pytest

from src.pipeline import PipelineConfig, PipelineDependencies, PipelineError, run_pipeline
from src.media.prompts import load_final_output_record


ROOT = Path(__file__).parents[1]
INPUT = ROOT / "experiments/creative_storyboards/08_animated_concise_narration.json"
RECORD_PATH = ROOT / "evidence/runs/CREATIVE-008-20261217T174258998695Z-b5d67d0e/04_output_record.json"
IDENTITY = ROOT / "media_production/CREATIVE-008/visual_identity.json"
PROMPTS = ROOT / "media_production/CREATIVE-008/image_prompts.json"
RECORD, _ = load_final_output_record(RECORD_PATH)


def make_dependencies(tmp_path: Path, events: list[str], *, draft_audio: bool = False) -> PipelineDependencies:
    def integration_runner(input_path, **kwargs):
        events.append("integration")
        kwargs["final_record_sink"](RECORD, RECORD_PATH)
        return {"object": "page"}

    def identity_runner(input_data, record, storyboard_hash, project_root, **kwargs):
        events.append("identity")
        project_root.mkdir(parents=True, exist_ok=True)
        identity_path = project_root / "visual_identity.json"
        prompts_path = project_root / "image_prompts.json"
        shutil.copyfile(IDENTITY, identity_path)
        shutil.copyfile(PROMPTS, prompts_path)
        return {"status": "success", "identity_path": str(identity_path), "prompts_path": str(prompts_path)}

    def image_runner(record, storyboard_hash, storyboard_path, identity, prompts, project_root, **kwargs):
        events.append("images")
        project_root.mkdir(parents=True, exist_ok=True)
        manifest = project_root / "manifest.json"
        manifest.write_text("{}", encoding="utf-8")
        return {"status": "success", "manifest_path": str(manifest)}

    def audio_runner(record, storyboard_hash, project_root, **kwargs):
        events.append("audio")
        project_root.mkdir(parents=True, exist_ok=True)
        manifest = project_root / "audio_manifest.json"
        manifest.write_text("{}", encoding="utf-8")
        return {
            "status": "success",
            "manifest_path": str(manifest),
            "production_ready": not draft_audio,
        }

    def export_runner(record_path, image_manifest, project_root, output_path, **kwargs):
        events.append("export")
        output_path.parent.mkdir(parents=True, exist_ok=True)
        output_path.write_text("self-contained multimedia html", encoding="utf-8")
        return {"status": "success", "output_path": str(output_path)}

    return PipelineDependencies(integration_runner, identity_runner, image_runner, audio_runner, export_runner)


def config(tmp_path: Path) -> PipelineConfig:
    return PipelineConfig(
        input_path=INPUT,
        production_profile="beginner_60s",
        correction_strategy="targeted_narration",
        output_root=tmp_path / "media",
    )


def test_dry_run_validates_without_calling_dependencies(tmp_path: Path) -> None:
    events: list[str] = []
    deps = make_dependencies(tmp_path, events)
    result = run_pipeline(config(tmp_path), live=False, dependencies=deps)
    assert result["status"] == "dry_run"
    assert result["max_requests"]["storyboard_corrections"] == 2
    assert result["max_requests"]["images"] == 6
    assert result["max_requests"]["audio"] == 6
    assert result["preflight_estimates"]["image_usd"] == 0.6
    assert result["preflight_estimates"]["audio_usd"] == 0.3
    assert events == []
    assert not (tmp_path / "media/CREATIVE-008").exists()


def test_successful_workflow_preserves_order_and_handoffs(tmp_path: Path) -> None:
    events: list[str] = []
    result = run_pipeline(config(tmp_path), live=True, dependencies=make_dependencies(tmp_path, events))
    assert events == ["integration", "identity", "images", "audio", "export"]
    assert result["final_status"] == "completed"
    assert result["production_ready"] is True
    assert Path(result["artifact_paths"]["final_output_record"]) == RECORD_PATH
    assert Path(result["artifact_paths"]["html"]).exists()
    summary = json.loads(Path(result["artifact_paths"]["pipeline_summary"]).read_text())
    assert summary["final_status"] == "completed"
    assert all(stage["status"] == "completed" for stage in summary["stages"])


def test_draft_audio_preview_does_not_claim_production_readiness(tmp_path: Path) -> None:
    events: list[str] = []
    result = run_pipeline(
        config(tmp_path), live=True, dependencies=make_dependencies(tmp_path, events, draft_audio=True)
    )
    assert result["final_status"] == "draft_preview"
    assert result["production_ready"] is False
    assert events[-1] == "export"


def test_storyboard_failure_blocks_all_media_stages(tmp_path: Path) -> None:
    events: list[str] = []

    def failed_integration(*_args, **_kwargs):
        events.append("integration")
        raise RuntimeError("synthetic storyboard failure")

    deps = make_dependencies(tmp_path, events)
    deps = PipelineDependencies(failed_integration, deps.identity_runner, deps.image_runner, deps.audio_runner, deps.export_runner)
    with pytest.raises(PipelineError, match="synthetic storyboard failure"):
        run_pipeline(config(tmp_path), live=True, dependencies=deps)
    assert events == ["integration"]
    summary_path = tmp_path / "media/CREATIVE-008/evidence/pipeline_summary.json"
    summary = json.loads(summary_path.read_text())
    assert summary["final_status"] == "failed"
    assert all(stage["status"] in {"failed", "skipped"} for stage in summary["stages"])


def test_identity_failure_skips_images_audio_and_export(tmp_path: Path) -> None:
    events: list[str] = []
    deps = make_dependencies(tmp_path, events)

    def failed_identity(*_args, **_kwargs):
        events.append("identity")
        raise RuntimeError("synthetic identity failure")

    deps = PipelineDependencies(deps.integration_runner, failed_identity, deps.image_runner, deps.audio_runner, deps.export_runner)
    with pytest.raises(PipelineError, match="synthetic identity failure"):
        run_pipeline(config(tmp_path), live=True, dependencies=deps)
    assert events == ["integration", "identity"]


def test_existing_outputs_block_live_run_without_stage_calls(tmp_path: Path) -> None:
    events: list[str] = []
    collision = tmp_path / "media/CREATIVE-008/manifest.json"
    collision.parent.mkdir(parents=True)
    collision.write_text("existing", encoding="utf-8")
    with pytest.raises(PipelineError, match="existing project outputs"):
        run_pipeline(config(tmp_path), live=True, dependencies=make_dependencies(tmp_path, events))
    assert events == []


def test_invalid_targeted_configuration_stops_before_dependencies(tmp_path: Path) -> None:
    bad = PipelineConfig(input_path=INPUT, correction_strategy="targeted_narration", output_root=tmp_path / "media")
    with pytest.raises(PipelineError, match="requires an active production profile"):
        run_pipeline(bad, live=True, dependencies=make_dependencies(tmp_path, []))


def test_request_limits_below_selected_profile_are_rejected_before_live_stages(tmp_path: Path) -> None:
    bad_images = config(tmp_path).model_copy(update={"max_image_requests": 5})
    with pytest.raises(PipelineError, match="max_image_requests"):
        run_pipeline(bad_images, live=True, dependencies=make_dependencies(tmp_path, []))
    bad_audio = config(tmp_path).model_copy(update={"max_audio_requests": 5})
    with pytest.raises(PipelineError, match="max_audio_requests"):
        run_pipeline(bad_audio, live=True, dependencies=make_dependencies(tmp_path, []))
