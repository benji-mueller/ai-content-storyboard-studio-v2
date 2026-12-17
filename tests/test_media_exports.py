"""Focused offline tests for the standalone HTML storyboard exporter."""

import json
import hashlib
import html
from unittest.mock import patch
from pathlib import Path

import pytest

from src.media.assets import AssetValidationError
from src.media.exports import HtmlExportError, export_html


ROOT = Path(__file__).parents[1]
PROJECT = ROOT / "media_production/CREATIVE-006"
RECORD = ROOT / "evidence/runs/CREATIVE-006-20261217T154401825860Z-f4bc8716/04_output_record.json"
MANIFEST = PROJECT / "manifest.json"
PROJECT_008 = ROOT / "media_production/CREATIVE-008"
RECORD_008 = ROOT / "evidence/runs/CREATIVE-008-20261217T174258998695Z-b5d67d0e/04_output_record.json"
MANIFEST_008 = PROJECT_008 / "manifest.json"
AUDIO_MANIFEST_008 = PROJECT_008 / "audio_manifest.json"


def test_successful_self_contained_export(tmp_path: Path) -> None:
    output = tmp_path / "storyboard.html"
    evidence = export_html(RECORD, MANIFEST, PROJECT, output)
    content = output.read_text(encoding="utf-8")
    assert evidence["status"] == "success"
    assert evidence["validation"]["scene_count"] == 6
    assert content.count('class="visual-card"') == 6
    assert content.count('class="production-entry"') == 6
    assert content.count("data:image/png;base64,") >= 6
    assert "https://" not in content


def test_export_preserves_original_content_and_timing(tmp_path: Path) -> None:
    output = tmp_path / "storyboard.html"
    export_html(RECORD, MANIFEST, PROJECT, output)
    content = output.read_text(encoding="utf-8")
    record = json.loads(RECORD.read_text(encoding="utf-8"))
    cumulative = 0
    for scene in record["scenes"]:
        cumulative += scene["duration_seconds"]
        assert scene["scene_title"] in content
        assert html.escape(scene["narration"], quote=True) in content
        assert f"{cumulative:02d}s" in content
        if scene["source_quote"]:
            assert html.escape(scene["source_quote"], quote=True) in content


def test_presentation_labels_are_human_readable_and_print_reveals_sources(tmp_path: Path) -> None:
    output = tmp_path / "storyboard.html"
    export_html(RECORD, MANIFEST, PROJECT, output)
    content = output.read_text(encoding="utf-8")
    assert "Video tutorial" in content
    assert "Medium shot" in content
    assert "medium_shot" not in content
    assert "@media print" in content
    assert ".source-details[open]" in content
    assert ".source-details summary { display:none" in content


def test_dynamic_text_is_html_escaped(tmp_path: Path) -> None:
    record = json.loads(RECORD.read_text(encoding="utf-8"))
    record["title"] = "<script>alert('x')</script>"
    record["scenes"][0]["narration"] = "Say <safe> & keep it."
    altered = tmp_path / "record.json"
    altered.write_text(json.dumps(record), encoding="utf-8")
    altered_manifest = json.loads(MANIFEST.read_text(encoding="utf-8"))
    altered_manifest["storyboard_sha256"] = hashlib.sha256(altered.read_bytes()).hexdigest()
    altered_manifest_path = tmp_path / "manifest.json"
    altered_manifest_path.write_text(json.dumps(altered_manifest), encoding="utf-8")
    output = tmp_path / "storyboard.html"
    export_html(altered, altered_manifest_path, PROJECT, output)
    content = output.read_text(encoding="utf-8")
    assert "&lt;script&gt;alert(&#x27;x&#x27;)&lt;/script&gt;" in content
    assert "Say &lt;safe&gt; &amp; keep it." in content
    assert "<script>alert('x')</script>" not in content


def test_invalid_or_missing_asset_blocks_export(tmp_path: Path) -> None:
    manifest = json.loads(MANIFEST.read_text(encoding="utf-8"))
    manifest["assets"][0]["path"] = "assets/missing.png"
    altered = tmp_path / "manifest.json"
    altered.write_text(json.dumps(manifest), encoding="utf-8")
    with pytest.raises(AssetValidationError):
        export_html(RECORD, altered, PROJECT, tmp_path / "storyboard.html")
    assert not (tmp_path / "storyboard.html").exists()


def test_output_evidence_is_written_only_after_success(tmp_path: Path) -> None:
    project = tmp_path / "project"
    project.mkdir()
    with pytest.raises((AssetValidationError, HtmlExportError)):
        export_html(RECORD, MANIFEST, project, project / "exports/storyboard.html")
    assert not (project / "evidence/html_export.json").exists()


def test_valid_audio_is_embedded_and_disclosed(tmp_path: Path) -> None:
    output = tmp_path / "multimedia.html"
    export_html(RECORD_008, MANIFEST_008, PROJECT_008, output, AUDIO_MANIFEST_008)
    content = output.read_text(encoding="utf-8")
    assert content.count("data:audio/mpeg;base64,") == 12
    assert content.count("<audio controls") == 12
    assert "AI-generated narration" in content
    assert "voice: marin" in content
    assert "Production-ready audio" in content
    assert "Measured narration" in content
    assert "RESERVE_EXCEEDED" not in content
    assert "other.pause()" in content
    assert "autoplay" not in content


def test_audio_manifest_hash_or_narration_mismatch_blocks_export(tmp_path: Path) -> None:
    manifest = json.loads(AUDIO_MANIFEST_008.read_text(encoding="utf-8"))
    manifest["assets"][0]["narration_sha256"] = "0" * 64
    altered = tmp_path / "audio_manifest.json"
    altered.write_text(json.dumps(manifest), encoding="utf-8")
    with pytest.raises(HtmlExportError, match="narration hash mismatch"):
        export_html(RECORD_008, MANIFEST_008, PROJECT_008, tmp_path / "storyboard.html", altered)
    assert not (tmp_path / "storyboard.html").exists()


def test_missing_audio_asset_blocks_export(tmp_path: Path) -> None:
    manifest = json.loads(AUDIO_MANIFEST_008.read_text(encoding="utf-8"))
    manifest["assets"][0]["path"] = "audio/missing.mp3"
    altered = tmp_path / "audio_manifest.json"
    altered.write_text(json.dumps(manifest), encoding="utf-8")
    with pytest.raises(HtmlExportError, match="audio asset is missing"):
        export_html(RECORD_008, MANIFEST_008, PROJECT_008, tmp_path / "storyboard.html", altered)


def test_audio_timing_metadata_mismatch_blocks_export(tmp_path: Path) -> None:
    manifest = json.loads(AUDIO_MANIFEST_008.read_text(encoding="utf-8"))
    manifest["assets"][0]["timing_status"] = "RESERVE_EXCEEDED"
    altered = tmp_path / "audio_manifest.json"
    altered.write_text(json.dumps(manifest), encoding="utf-8")
    with pytest.raises(HtmlExportError, match="timing status mismatch"):
        export_html(RECORD_008, MANIFEST_008, PROJECT_008, tmp_path / "storyboard.html", altered)


def test_timing_violation_is_labelled_draft_preview(tmp_path: Path) -> None:
    manifest = json.loads(AUDIO_MANIFEST_008.read_text(encoding="utf-8"))
    manifest["assets"][0]["measured_duration_seconds"] = 7.0
    manifest["assets"][0]["remaining_visual_time_seconds"] = 1.0
    manifest["assets"][0]["timing_status"] = "RESERVE_EXCEEDED"
    manifest["production_ready"] = False
    altered = tmp_path / "audio_manifest.json"
    altered.write_text(json.dumps(manifest), encoding="utf-8")
    with patch("src.media.audio._inspect_audio", side_effect=[7.0, 4.752, 4.656, 3.768, 5.064, 4.368]):
        output = tmp_path / "draft.html"
        export_html(RECORD_008, MANIFEST_008, PROJECT_008, output, altered)
    content = output.read_text(encoding="utf-8")
    assert "Draft audio · timing violations" in content
    assert "RESERVE_EXCEEDED" in content
    assert "Timing validation is not final editorial or technical approval." in content


def test_empty_narration_has_no_broken_audio_control(tmp_path: Path) -> None:
    record = json.loads(RECORD_008.read_text(encoding="utf-8"))
    record["scenes"][0]["narration"] = ""
    altered_record = tmp_path / "record.json"
    altered_record.write_text(json.dumps(record), encoding="utf-8")
    altered_hash = hashlib.sha256(altered_record.read_bytes()).hexdigest()

    image_manifest = json.loads(MANIFEST_008.read_text(encoding="utf-8"))
    image_manifest["storyboard_sha256"] = altered_hash
    altered_images = tmp_path / "images.json"
    altered_images.write_text(json.dumps(image_manifest), encoding="utf-8")

    audio_manifest = json.loads(AUDIO_MANIFEST_008.read_text(encoding="utf-8"))
    audio_manifest["storyboard_sha256"] = altered_hash
    audio_manifest["assets"] = audio_manifest["assets"][1:]
    altered_audio = tmp_path / "audio.json"
    altered_audio.write_text(json.dumps(audio_manifest), encoding="utf-8")

    output = tmp_path / "empty-narration.html"
    export_html(altered_record, altered_images, PROJECT_008, output, altered_audio)
    content = output.read_text(encoding="utf-8")
    assert content.count("<audio controls") == 10
    assert 'data-audio-slot="scene-1"' in content
