# Unified Multimedia Production Pipeline

`src/pipeline.py` is a bounded orchestration entry point for a validated storyboard and its derivative media. It coordinates the existing storyboard integration, production correction, visual identity, image generation, narration and self-contained HTML exporter without replacing their validation logic.

## CLI

Dry-run is the default:

```bash
.venv/bin/python -m src.pipeline \
  experiments/creative_storyboards/08_animated_concise_narration.json \
  --production-profile beginner_60s \
  --correction-strategy targeted_narration \
  --image-model gpt-image-2.6-flare \
  --image-quality low \
  --max-image-requests 6 \
  --image-budget-limit 2 \
  --audio-model gpt-4o-mini-tts \
  --voice marin \
  --speed 1.0 \
  --max-audio-requests 6 \
  --output-root media_production
```

Dry-run validates the input, production profile and settings, then reports planned stages, request limits and application-side cost estimates. It performs no OpenAI calls, no Notion calls and no writes.

The subsequent live command requires explicit authorization:

```bash
.venv/bin/python -m src.pipeline \
  experiments/creative_storyboards/08_animated_concise_narration.json \
  --production-profile beginner_60s \
  --correction-strategy targeted_narration \
  --image-model gpt-image-2.6-flare \
  --image-quality low \
  --max-image-requests 6 \
  --image-budget-limit 2 \
  --audio-model gpt-4o-mini-tts \
  --voice marin \
  --speed 1.0 \
  --max-audio-requests 6 \
  --output-root media_production \
  --live
```

`beginner_60s` is an explicitly selected beginner experiment profile: six scenes, 60 seconds, 100 maximum narration words, 130 WPM, 20% reserved time and at most two correction attempts. It is not imposed on other storyboard formats.

## Stage handoffs

The integration exposes the validated `04_output_record.json` path through a backward-compatible artifact callback. The pipeline passes that actual path and record hash to the media stages. Identity generation returns the identity and prompt paths; image generation returns the validated image manifest; audio generation returns the validated audio manifest; and the HTML exporter returns the final output path. The pipeline does not search for the newest evidence directory or infer artifact names from timestamps.

Media stages run only after storyboard validation and confirmed Notion delivery. A failed or uncertain upstream stage skips dependent stages. Existing module retry limits remain in force, and the pipeline adds no retry, resume, rollback, parallelism or automatic correction behavior.

## Evidence and status

Each live media project receives `evidence/pipeline_summary.json` containing the pipeline run ID, input hash, configuration, stage status and duration, actual artifact paths, production readiness, safe failure information and human-review requirement. Existing stage evidence remains in its existing location.

Audio timing violations may produce a complete `draft_preview` HTML export, but set `production_ready` to false. A completed pipeline is not final editorial, factual or technical approval; human review remains required.

Image and audio preflight costs are application-side planning estimates, not guaranteed provider billing caps. Actual provider usage may be unavailable.
