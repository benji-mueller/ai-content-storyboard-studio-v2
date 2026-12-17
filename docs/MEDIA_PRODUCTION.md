# Media Production Extension

## Purpose and boundary

This is a standalone extension for turning an existing validated `FinalOutputRecord` into visual production deliverables. It does not change storyboard generation, structural validation, production validation, correction, duplicate protection, or Notion delivery. Reusable contracts and prompt helpers live under `src/media/`; project-specific assets and artifacts live under `media_production/<PROJECT_ID>/`.

The input is the validated storyboard, which remains the single source of truth. The extension must preserve every scene's narration, duration, visual direction, shot type, on-screen text, and `source_quote` exactly. It must not rewrite or truncate storyboard content.

## Visual identity

The identity is reusable JSON, stored with the production project and applied to every scene. The implementation uses strict Pydantic contracts:

```json
{
  "illustration_style": "professional black-and-white graphite pencil illustration",
  "presenter": {
    "identity": "consistent female presenter",
    "appearance": "friendly adult presenter",
    "clothing": "consistent simple studio clothing"
  },
  "camera": "Sony Alpha 7R III with zoom lens",
  "environment": "bright minimalist studio",
  "lighting": "bright, soft, even studio lighting",
  "colour_palette": ["black", "white", "graphite grey"],
  "aspect_ratio": "16:9 landscape",
  "consistency_requirements": [
    "preserve presenter identity, clothing and proportions across scenes",
    "preserve camera model and zoom-lens appearance",
    "preserve studio layout, lighting direction and monochrome palette",
    "change only the scene action, framing and composition required by the storyboard"
  ]
}
```

## Deterministic image prompts

Python should construct one prompt per scene from four data blocks, in a stable order:

1. Shared visual identity.
2. Scene number, scene title, shot type and duration.
3. The existing `visual_direction` verbatim.
4. Fixed constraints requiring a single 16:9 graphite illustration and cross-scene continuity.

The prompt builder makes no LLM call and must not infer new factual content. Scene narration, on-screen text and source quotations are metadata for the manifest and exports, not material to rewrite into the image prompt. A future image provider receives the deterministic prompt and returns an externally generated image.

## Visual asset contract

There is exactly one primary image asset per scene. A manifest records the relationship:

```json
{
  "project_id": "CREATIVE-006",
  "storyboard_sha256": "<hash of preserved input record>",
  "assets": [
    {
      "scene_number": 1,
      "path": "assets/scene_001.png",
      "provider": "external",
      "provenance": "<provider or artist attribution>",
      "prompt": "<deterministically constructed prompt>",
      "width": 1920,
      "height": 1080,
      "mime_type": "image/png"
    }
  ]
}
```

Paths are project-relative, normalized and constrained to the project asset directory. Validation requires one mapping for each scene, no duplicate scene numbers or paths, an existing readable image, supported format, positive dimensions, 16:9-compatible dimensions, and a manifest `project_id` equal to the storyboard project ID. Asset provenance must distinguish externally supplied illustrations from a future replaceable image-generation provider.

## HTML storyboard export

HTML is the primary creative output. A standalone exporter uses the validated storyboard and manifest and embeds the exact validated image bytes as base64, so the file can be opened or shared without a project asset directory.

- **Visual storyboard mode:** responsive scene grid, three columns on wide screens, cumulative timing and an image lightbox.
- **Production storyboard mode:** detailed scene entries with the verbatim narration, visual direction, shot type, on-screen text, timing and expandable source information.
- **Print styling:** browser-native print/save-to-PDF is supported for the active view. No PDF library is required for the primary workflow.

The export step must fail rather than silently omit an image or substitute a different asset. PNG and JPEG are supported image formats. Target image ratio is 16:9 with a relative tolerance of 2%. SHA-256 hashes identify input records and image assets. Separate PDF generation with ReportLab/pypdf is deferred as an optional future export.

## Minimal standalone structure

```text
media_production/
├── input/                 # copied or referenced validated FinalOutputRecord
├── assets/                # scene_001.png ... scene_006.png
├── audio/                 # reserved for the next narration phase
├── manifest.json
├── prompts.py             # deterministic prompt construction
├── assets.py              # manifest and image validation
├── image_generation.py    # bounded optional OpenAI image generation
├── visual_identity_generation.py # bounded structured identity generation
├── exports.py             # self-contained interactive HTML export
├── audio.py               # bounded TTS generation and measured timing
└── run.py                 # standalone orchestration
```

Reusable implementation modules are kept in `src/media/` rather than in this project folder. The current modules include deterministic prompt construction and reusable Pillow-backed asset validation. The current deterministic prompt artifact is `media_production/CREATIVE-006/image_prompts.json`; it stores `planned_prompt` separately from an optional `generation_prompt`, which may be unknown for externally supplied images. Project-specific extraction, manifest, assets and evidence are kept under `media_production/CREATIVE-006/`.

The original storyboard and historical run evidence stay in their existing locations and are read-only inputs. The media project stores a preserved input copy or content hash, but does not overwrite the historical record.

## Validation and evidence

Before export, Python should verify:

- input is a validated `FinalOutputRecord`;
- project ID is present and consistent across input, manifest and output directory;
- scene numbers are unique, sequential and complete;
- every scene has exactly one asset mapping;
- every asset path is safe, exists, is readable and decodes as an image;
- image dimensions and aspect ratio meet the contract;
- no asset is mapped to multiple scenes;
- export inputs use the same manifest and asset hashes;
- output PDFs are created and readable.

Write a media-production evidence record containing the input project ID and hash, manifest, asset provenance, validation results, export paths, export status and timestamps. Do not store credentials, authorization headers or sensitive provider configuration. Preserve failed validation evidence without producing incomplete exports.

## Scope and unresolved decisions

This phase does not integrate Firefly, call an image API, generate video, add LLM prompt construction, alter correction architecture, or manually rewrite storyboard content. Externally generated illustrations are supported through the manifest today; the provider adapter remains replaceable.

Pillow 13.0.0 is installed for image decoding and validation. No additional dependency is required for HTML export or the optional image-generation controller. Image generation is dry-run by default and requires an explicit `--live` flag; the default controller uses one request per scene, a six-image cap, a conservative $0.10-per-image preflight estimate and a $2 application-side budget limit. It sends no `response_format` parameter because GPT Image models return base64 image data by default. ReportLab and pypdf remain deferred for an optional future PDF export. Audio recording/TTS and measured narration timing are deferred to the next production phase.

Audio narration is now supported as a standalone, dry-run-first phase. The module generates one MP3 per nonempty scene narration, measures each file with `ffprobe`, verifies decoding with `ffmpeg`, and writes `audio_manifest.json` only after all requested assets pass validation. The original narration is stored verbatim with its hash. Timing is compared with both the full scene duration and the configured 80% narration reserve. `PASS`, `RESERVE_EXCEEDED`, `SCENE_EXCEEDED` and `INVALID_AUDIO` are recorded; timing failures set `production_ready` to false while still allowing a clearly labelled `draft_preview`, without rewriting narration, changing speed or changing scene durations. Empty narration does not trigger an API request. The default provider settings are `gpt-4o-mini-tts`, `marin`, MP3, speed 1.0, 60-second timeout and zero SDK retries. The default speaking instruction is specific to the current CREATIVE-008 prototype and is configurable rather than universal.

Run offline planning with:

```bash
.venv/bin/python -m src.media.audio \
  evidence/runs/CREATIVE-008-20261217T174258998695Z-b5d67d0e/04_output_record.json \
  media_production/CREATIVE-008
```

Use `--live` only with explicit approval. The preflight estimate is an application-side planning value per nonempty scene, not a guaranteed provider billing cap. Audio generation is labelled AI-generated and the current Speech API model has a documented January 6, 2027 shutdown limitation; the provider call is isolated for future migration.

## Automatic visual identity

`src/media/visual_identity_generation.py` can derive a validated `VisualIdentity` from an original creative brief and validated storyboard using one structured text-model request. It is dry-run by default, permits at most one request, disables SDK retries, refuses to overwrite existing identity/prompt artifacts, and then uses the existing deterministic prompt builder. A manually supplied identity can be validated and used with `--manual-identity` without an API call.
