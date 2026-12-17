"""Standalone dependency-free interactive HTML storyboard exporter."""

from __future__ import annotations

import argparse
import base64
import hashlib
import html
import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from ..output_validation import FinalOutputRecord
from .assets import AssetValidationError, sha256_file, validate_asset_manifest
from .audio import AudioGenerationError, AudioManifest, validate_audio_manifest
from .prompts import load_final_output_record


class HtmlExportError(ValueError):
    """Raised when an HTML storyboard cannot be safely produced."""


def _esc(value: Any, *, attribute: bool = False) -> str:
    return html.escape(str(value), quote=True)


def _human_label(value: str) -> str:
    """Render an identifier for people while leaving the source value unchanged."""

    return value.replace("_", " ").capitalize()


def _data_uri(path: Path, mime_type: str, expected_hash: str | None) -> str:
    raw = path.read_bytes()
    actual_hash = hashlib.sha256(raw).hexdigest()
    if expected_hash is None or actual_hash != expected_hash:
        raise HtmlExportError(f"embedded asset hash mismatch: {path}")
    return f"data:{mime_type};base64,{base64.b64encode(raw).decode('ascii')}"


def _scene_asset_map(manifest: Any, project_root: Path) -> dict[int, tuple[Path, str]]:
    result: dict[int, tuple[Path, str]] = {}
    for asset in manifest.assets:
        path = (project_root / asset.path).resolve()
        result[asset.scene_number] = (path, _data_uri(path, asset.mime_type, asset.sha256))
    return result


def _scene_audio_map(
    manifest: AudioManifest | None, project_root: Path
) -> dict[int, tuple[Any, str]]:
    if manifest is None:
        return {}
    result: dict[int, tuple[Any, str]] = {}
    for asset in manifest.assets:
        path = (project_root / asset.path).resolve()
        result[asset.scene_number] = (
            asset,
            _data_uri(path, asset.mime_type, asset.audio_sha256),
        )
    return result


def _audio_control_markup(
    scene_number: int,
    audio_map: dict[int, tuple[Any, str]],
) -> str:
    if scene_number not in audio_map:
        return ""
    asset, audio_uri = audio_map[scene_number]
    return f'''<div class="scene-audio">
  <p class="audio-label">AI narration · {_esc(asset.measured_duration_seconds, attribute=False)}s · {_esc(asset.timing_status)}</p>
  <audio controls preload="none" aria-label="Scene {scene_number} AI narration"><source src="{_esc(audio_uri, attribute=True)}" type="audio/mpeg">Audio playback is unavailable.</audio>
</div>'''


def _audio_summary_markup(audio_manifest: AudioManifest | None) -> str:
    if audio_manifest is None:
        return ""
    total_measured = sum(asset.measured_duration_seconds for asset in audio_manifest.assets)
    total_estimated = sum(asset.estimated_duration_seconds for asset in audio_manifest.assets)
    label = "Production-ready audio" if audio_manifest.production_ready else "Draft audio · timing violations"
    return f'''<aside class="audio-summary" aria-label="Audio narration summary">
  <strong>{_esc(label)}</strong>
  <span>AI-generated narration · voice: {_esc(audio_manifest.generation_settings.voice)} · {len(audio_manifest.assets)} clips</span>
  <span>Estimated {total_estimated:.3f}s · measured {total_measured:.3f}s</span>
  <small>Timing validation is not final editorial or technical approval.</small>
</aside>'''


def _scene_visual_markup(
    record: FinalOutputRecord,
    asset_map: dict[int, tuple[Path, str]],
    audio_map: dict[int, tuple[Any, str]],
) -> str:
    cumulative = 0
    cards: list[str] = []
    for scene in record.scenes:
        start = cumulative
        cumulative += scene.duration_seconds
        end = cumulative
        path, image_uri = asset_map[scene.scene_number]
        cards.append(
            f'''<article class="visual-card" data-scene="{scene.scene_number}">
  <button class="image-button" type="button" data-lightbox-src="{_esc(image_uri, attribute=True)}" data-lightbox-alt="{_esc(scene.scene_title, attribute=True)}">
    <img src="{_esc(image_uri, attribute=True)}" alt="Scene {scene.scene_number}: {_esc(scene.scene_title, attribute=True)}" loading="lazy">
  </button>
  <div class="scene-card-meta">
    <span class="scene-number">Scene {scene.scene_number}</span>
    <h3>{_esc(scene.scene_title)}</h3>
    <span>{scene.duration_seconds} seconds · {start:02d}–{end:02d}s</span>
  </div>
  {_audio_control_markup(scene.scene_number, audio_map)}
</article>'''
        )
    return "\n".join(cards)


def _scene_production_markup(
    record: FinalOutputRecord,
    asset_map: dict[int, tuple[Path, str]],
    audio_map: dict[int, tuple[Any, str]],
) -> str:
    cumulative = 0
    entries: list[str] = []
    for scene in record.scenes:
        start = cumulative
        cumulative += scene.duration_seconds
        end = cumulative
        _, image_uri = asset_map[scene.scene_number]
        source_details = ""
        if scene.source_quote is not None:
            source_details = f'''<details class="source-details">
  <summary>Source information</summary>
  <p><strong>Reference:</strong> {_esc(record.source_reference)} · <strong>Pages:</strong> {_esc(record.source_pages or "Not specified")}</p>
  <blockquote>{_esc(scene.source_quote)}</blockquote>
</details>'''
        else:
            source_details = f'''<details class="source-details">
  <summary>Source information</summary>
  <p><strong>Reference:</strong> {_esc(record.source_reference)} · <strong>Pages:</strong> {_esc(record.source_pages or "Not specified")}</p>
  <p>No scene-specific source quotation was recorded.</p>
</details>'''
        audio_details = _audio_control_markup(scene.scene_number, audio_map)
        timing_details = ""
        if scene.scene_number in audio_map:
            audio_asset = audio_map[scene.scene_number][0]
            timing_details = f'''<dt>Estimated narration</dt><dd>{audio_asset.estimated_duration_seconds:.3f} seconds</dd>
      <dt>Measured narration</dt><dd>{audio_asset.measured_duration_seconds:.3f} seconds</dd>
      <dt>Narration budget</dt><dd>{audio_asset.narration_budget_seconds:.3f} seconds</dd>
      <dt>Visual demonstration time</dt><dd>{audio_asset.remaining_visual_time_seconds:.3f} seconds</dd>
      <dt>Timing status</dt><dd>{_esc(audio_asset.timing_status)}</dd>'''
        entries.append(
            f'''<article class="production-entry" data-scene="{scene.scene_number}">
  <div class="production-image"><img src="{_esc(image_uri, attribute=True)}" alt="Scene {scene.scene_number}: {_esc(scene.scene_title, attribute=True)}"></div>
  <div class="production-copy">
    <p class="eyebrow">Scene {scene.scene_number} · {scene.duration_seconds} seconds · {start:02d}–{end:02d}s</p>
    <h2>{_esc(scene.scene_title)}</h2>
    <dl>
      <dt>Shot type</dt><dd>{_esc(_human_label(scene.shot_type))}</dd>
      <dt>Visual direction</dt><dd>{_esc(scene.visual_direction)}</dd>
      <dt>Narration</dt><dd class="narration" data-audio-slot="scene-{scene.scene_number}">{_esc(scene.narration)}</dd>
      {timing_details}
      <dt>On-screen text</dt><dd>{_esc(scene.on_screen_text)}</dd>
    </dl>
    {audio_details}
    {source_details}
  </div>
</article>'''
        )
    return "\n".join(entries)


def _document(
    record: FinalOutputRecord,
    manifest: Any,
    asset_map: dict[int, tuple[Path, str]],
    audio_manifest: AudioManifest | None,
    audio_map: dict[int, tuple[Any, str]],
) -> str:
    title = _esc(record.title)
    visual = _scene_visual_markup(record, asset_map, audio_map)
    production = _scene_production_markup(record, asset_map, audio_map)
    audio_summary = _audio_summary_markup(audio_manifest)
    return f'''<!doctype html>
<html lang="{_esc(record.language, attribute=True)}">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<meta name="description" content="Interactive storyboard for {_esc(record.project_id, attribute=True)}">
<title>{title} · Storyboard</title>
<style>
:root {{ color-scheme: light; --ink:#171717; --muted:#666; --line:#d9d9d9; --paper:#fff; --soft:#f5f5f2; }}
* {{ box-sizing:border-box; }}
body {{ margin:0; background:var(--paper); color:var(--ink); font-family: Georgia, 'Times New Roman', serif; line-height:1.5; }}
button {{ font:inherit; color:inherit; }}
.wrap {{ width:min(1240px, calc(100% - 48px)); margin:0 auto; }}
header {{ padding:56px 0 34px; border-bottom:1px solid var(--line); }}
.kicker, .eyebrow, .label {{ font:700 0.72rem/1.2 Arial, sans-serif; letter-spacing:.11em; text-transform:uppercase; color:var(--muted); }}
h1 {{ max-width:900px; margin:10px 0 24px; font-size:clamp(2rem, 4vw, 4rem); line-height:1.05; font-weight:500; }}
.project-meta {{ display:grid; grid-template-columns:repeat(4, minmax(0,1fr)); gap:18px; margin:0; }}
.project-meta div {{ border-top:1px solid var(--line); padding-top:10px; }}
.project-meta dt {{ font:700 .7rem Arial,sans-serif; color:var(--muted); text-transform:uppercase; letter-spacing:.08em; }}
.project-meta dd {{ margin:4px 0 0; font-size:1rem; }}
.toolbar {{ display:flex; justify-content:space-between; align-items:center; gap:20px; padding:24px 0; }}
.mode-switch {{ display:flex; gap:4px; border-bottom:1px solid var(--ink); }}
.mode-switch button {{ background:none; border:0; padding:8px 12px; cursor:pointer; }}
.mode-switch button[aria-pressed="true"] {{ background:var(--ink); color:white; }}
.view-note {{ color:var(--muted); font-size:.95rem; }}
.visual-grid {{ display:grid; grid-template-columns:repeat(3, minmax(0,1fr)); gap:28px 22px; padding:8px 0 64px; }}
.visual-card {{ min-width:0; }}
.image-button {{ display:block; width:100%; padding:0; border:0; background:var(--soft); cursor:zoom-in; }}
.image-button img, .production-image img {{ display:block; width:100%; height:auto; aspect-ratio:16/9; object-fit:contain; }}
.scene-card-meta {{ border-top:1px solid var(--ink); padding:11px 0 0; display:grid; grid-template-columns:1fr auto; gap:3px 10px; }}
.scene-card-meta h3 {{ grid-column:1 / -1; margin:0; font-size:1.35rem; font-weight:500; }}
.scene-card-meta span:last-child {{ color:var(--muted); font-size:.88rem; }}
.scene-number {{ font:700 .72rem Arial,sans-serif; letter-spacing:.08em; text-transform:uppercase; }}
.scene-audio {{ margin-top:12px; display:grid; gap:5px; }}
.audio-label {{ margin:0; color:var(--muted); font:700 .68rem Arial,sans-serif; letter-spacing:.06em; text-transform:uppercase; }}
.scene-audio audio {{ width:100%; height:32px; }}
.audio-summary {{ display:flex; flex-wrap:wrap; gap:6px 16px; margin:0 0 24px; padding:12px 14px; border:1px solid var(--line); background:var(--soft); font: .85rem Arial,sans-serif; }}
.audio-summary strong {{ font-weight:700; }}
.audio-summary small {{ width:100%; color:var(--muted); }}
.production-list {{ padding:8px 0 64px; }}
.production-entry {{ display:grid; grid-template-columns:minmax(360px, 46%) 1fr; gap:42px; padding:34px 0; border-top:1px solid var(--line); }}
.production-image {{ align-self:start; background:var(--soft); }}
.production-copy h2 {{ margin:4px 0 22px; font-size:2rem; font-weight:500; line-height:1.1; }}
.production-copy dl {{ display:grid; grid-template-columns:145px 1fr; gap:12px 20px; margin:0; }}
.production-copy dt {{ font:700 .72rem Arial,sans-serif; letter-spacing:.08em; text-transform:uppercase; color:var(--muted); }}
.production-copy dd {{ margin:0; }}
.narration {{ font-size:1.12rem; }}
.source-details {{ margin-top:24px; border-top:1px solid var(--line); padding-top:14px; }}
.source-details summary {{ cursor:pointer; font:700 .75rem Arial,sans-serif; letter-spacing:.08em; text-transform:uppercase; }}
blockquote {{ margin:12px 0 0; padding-left:16px; border-left:2px solid var(--ink); }}
.lightbox {{ position:fixed; inset:0; z-index:10; display:grid; place-items:center; padding:34px; background:rgba(255,255,255,.96); }}
.lightbox[hidden], [hidden] {{ display:none; }}
.lightbox img {{ max-width:min(1100px, 92vw); max-height:86vh; object-fit:contain; }}
.lightbox-close {{ position:absolute; top:18px; right:26px; border:0; background:none; cursor:pointer; font:2rem Arial,sans-serif; }}
footer {{ border-top:1px solid var(--line); padding:22px 0 42px; color:var(--muted); font-size:.86rem; }}
@media (max-width:900px) {{ .visual-grid {{ grid-template-columns:repeat(2, minmax(0,1fr)); }} .project-meta {{ grid-template-columns:repeat(2,1fr); }} .production-entry {{ grid-template-columns:1fr; gap:22px; }} }}
@media (max-width:560px) {{ .wrap {{ width:min(100% - 28px, 1240px); }} header {{ padding-top:34px; }} .visual-grid {{ grid-template-columns:1fr; }} .project-meta {{ grid-template-columns:1fr; }} .toolbar {{ align-items:flex-start; flex-direction:column; }} .production-copy dl {{ grid-template-columns:1fr; gap:4px; }} .production-copy dd {{ margin-bottom:12px; }} }}
@media print {{ .wrap {{ width:100%; }} header {{ padding:20px 0; }} .toolbar, footer, .lightbox, .scene-audio {{ display:none !important; }} .visual-grid {{ grid-template-columns:repeat(3,1fr); gap:12px; }} .production-entry {{ break-inside:avoid; grid-template-columns:42% 1fr; }} .source-details, .source-details[open] {{ display:block !important; }} .source-details > * {{ display:block !important; }} .source-details summary {{ display:none !important; }} body[data-mode="visual"] .production-list, body[data-mode="production"] .visual-grid {{ display:none; }} body[data-mode="visual"] .visual-grid, body[data-mode="production"] .production-list {{ display:grid; }} }}
</style>
</head>
<body data-mode="visual">
<header><div class="wrap">
  <p class="kicker">Interactive storyboard · {_esc(_human_label(record.content_format))}</p>
  <h1>{title}</h1>
  <dl class="project-meta">
    <div><dt>Project ID</dt><dd>{_esc(record.project_id)}</dd></div>
    <div><dt>Audience</dt><dd>{_esc(record.target_audience)}</dd></div>
    <div><dt>Learning objective</dt><dd>{_esc(record.learning_objective)}</dd></div>
    <div><dt>Language · duration · scenes</dt><dd>{_esc(record.language)} · {record.duration_seconds}s · {len(record.scenes)}</dd></div>
    <div><dt>Status</dt><dd>{_esc(record.status)}</dd></div>
  </dl>
</div></header>
<main class="wrap">
  <div class="toolbar">
    <div class="mode-switch" role="group" aria-label="Storyboard viewing mode">
      <button type="button" data-mode-button="visual" aria-pressed="true">Visual storyboard</button>
      <button type="button" data-mode-button="production" aria-pressed="false">Production storyboard</button>
    </div>
    <p class="view-note" id="view-note">Six-scene visual overview</p>
  </div>
  {audio_summary}
  <section class="visual-grid" data-view="visual" aria-label="Visual storyboard">{visual}</section>
  <section class="production-list" data-view="production" hidden aria-label="Production storyboard">{production}</section>
</main>
<div class="lightbox" hidden role="dialog" aria-modal="true" aria-label="Expanded scene illustration">
  <button class="lightbox-close" type="button" aria-label="Close expanded illustration">×</button>
  <img alt="">
</div>
<footer><div class="wrap">Source: {_esc(record.source_title)} · {_esc(record.source_reference)} · {_esc(record.source_pages or "Not specified")}. Illustrations are conceptual and have not been technically verified.{" AI-generated narration is provided for draft review." if audio_manifest is not None else ""}</div></footer>
<script>
(function () {{
  const body = document.body;
  const note = document.getElementById('view-note');
  const visual = document.querySelector('[data-view="visual"]');
  const production = document.querySelector('[data-view="production"]');
  document.querySelectorAll('[data-mode-button]').forEach(function (button) {{
    button.addEventListener('click', function () {{
      const mode = button.dataset.modeButton;
      body.dataset.mode = mode;
      visual.hidden = mode !== 'visual';
      production.hidden = mode !== 'production';
      document.querySelectorAll('[data-mode-button]').forEach(function (item) {{ item.setAttribute('aria-pressed', item === button ? 'true' : 'false'); }});
      note.textContent = mode === 'visual' ? 'Six-scene visual overview' : 'Detailed production notes';
    }});
  }});
  const lightbox = document.querySelector('.lightbox');
  const lightboxImage = lightbox.querySelector('img');
  function closeLightbox() {{ lightbox.hidden = true; lightboxImage.src = ''; }}
  document.querySelectorAll('[data-lightbox-src]').forEach(function (button) {{
    button.addEventListener('click', function () {{ lightboxImage.src = button.dataset.lightboxSrc; lightboxImage.alt = button.dataset.lightboxAlt; lightbox.hidden = false; }});
  }});
  lightbox.querySelector('.lightbox-close').addEventListener('click', closeLightbox);
  lightbox.addEventListener('click', function (event) {{ if (event.target === lightbox) closeLightbox(); }});
  document.addEventListener('keydown', function (event) {{ if (event.key === 'Escape') closeLightbox(); }});
  document.querySelectorAll('audio').forEach(function (player) {{
    player.addEventListener('play', function () {{
      document.querySelectorAll('audio').forEach(function (other) {{ if (other !== player) other.pause(); }});
    }});
  }});
}}());
</script>
</body>
</html>'''


def export_html(
    storyboard_path: str | Path,
    manifest_path: str | Path,
    project_root: str | Path,
    output_path: str | Path,
    audio_manifest_path: str | Path | None = None,
) -> dict[str, Any]:
    """Validate inputs, write a self-contained HTML storyboard, and return evidence."""

    record, input_hash = load_final_output_record(storyboard_path)
    manifest = validate_asset_manifest(manifest_path, storyboard_path, project_root)
    project_path = Path(project_root).resolve()
    asset_map = _scene_asset_map(manifest, project_path)
    if set(asset_map) != {scene.scene_number for scene in record.scenes}:
        raise HtmlExportError("validated manifest does not cover every storyboard scene")
    audio_manifest = None
    if audio_manifest_path is not None:
        try:
            audio_manifest = validate_audio_manifest(
                audio_manifest_path, storyboard_path, project_path
            )
        except AudioGenerationError as error:
            raise HtmlExportError(str(error)) from error
    audio_map = _scene_audio_map(audio_manifest, project_path)
    document = _document(record, manifest, asset_map, audio_manifest, audio_map)
    if "src=\"http" in document or "href=\"http" in document:
        raise HtmlExportError("external resource dependency detected")
    if any(_esc(scene.narration) not in document for scene in record.scenes):
        raise HtmlExportError("original narration was not preserved in HTML")
    for scene in record.scenes:
        if scene.source_quote is not None and _esc(scene.source_quote) not in document:
            raise HtmlExportError(f"source quotation missing for scene {scene.scene_number}")
    if audio_manifest is not None:
        for asset in audio_manifest.assets:
            if f"data:audio/mpeg;base64," not in document:
                raise HtmlExportError("validated audio was not embedded in HTML")
            if _esc(asset.narration) not in document:
                raise HtmlExportError(f"audio narration missing for scene {asset.scene_number}")
    output = Path(output_path)
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(document, encoding="utf-8")
    output_hash = sha256_file(output)
    manifest_hash = sha256_file(manifest_path)
    try:
        output_label = str(output.resolve().relative_to(project_path))
    except ValueError:
        output_label = str(output.resolve())
    evidence = {
        "project_id": record.project_id,
        "recorded_at": datetime.now(timezone.utc).isoformat().replace("+00:00", "Z"),
        "input_record_sha256": input_hash,
        "manifest_sha256": manifest_hash,
        "asset_hashes": {str(asset.scene_number): asset.sha256 for asset in manifest.assets},
        "output_path": output_label,
        "output_sha256": output_hash,
        "validation": {
            "status": "passed",
            "scene_count": len(record.scenes),
            "visual_mode_scene_count": document.count('class="visual-card"'),
            "production_mode_scene_count": document.count('class="production-entry"'),
            "embedded_images": len(asset_map),
            "external_resources": False,
            "narration_preserved": True,
            "source_quotes_preserved": True,
        },
        "status": "success",
        "editorial_note": "Illustrations are conceptual and have not been technically verified camera representations.",
    }
    if audio_manifest is not None:
        evidence["audio_manifest_sha256"] = sha256_file(audio_manifest_path)
        evidence["audio_asset_hashes"] = {
            str(asset.scene_number): asset.audio_sha256 for asset in audio_manifest.assets
        }
        evidence["audio_embedded"] = True
        evidence["audio_production_ready"] = audio_manifest.production_ready
        evidence["audio_voice"] = audio_manifest.generation_settings.voice
        evidence["audio_disclosure"] = audio_manifest.ai_generated_disclosure
    if output.resolve().is_relative_to(project_path):
        evidence_path = project_path / "evidence/html_export.json"
        evidence_path.write_text(json.dumps(evidence, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    return evidence


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Export a self-contained interactive HTML storyboard.")
    parser.add_argument("storyboard", help="Validated FinalOutputRecord JSON")
    parser.add_argument("manifest", help="Validated visual asset manifest JSON")
    parser.add_argument("project_root", help="Media project directory")
    parser.add_argument("output", help="Output HTML path")
    parser.add_argument("--audio-manifest", help="Optional validated audio manifest JSON")
    args = parser.parse_args()
    result = export_html(
        args.storyboard,
        args.manifest,
        args.project_root,
        args.output,
        audio_manifest_path=args.audio_manifest,
    )
    print(f"HTML storyboard exported: {result['output_path']}")
