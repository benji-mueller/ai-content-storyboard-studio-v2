# CREATIVE-005 Live Automatic-Correction Analysis

**Run:** `evidence/runs/CREATIVE-005-20261217T151328382074Z-8e563814/`
**Profile:** `beginner_60s`
**Model:** `gpt-4.1-mini-2025-04-14`
**Outcome:** Failed safely after two correction attempts; no Notion page was created.

## Evidence review

The latest CREATIVE-005 run contains the input, initial request and response, selected profile, both correction requests and responses, aggregate production attempt history, and the final run summary. `04_output_record.json` and `05_notion_response.json` are absent, which is correct for a failed correction run. No API call was repeated during this analysis.

The run summary records:

- `last_completed_stage`: `production_validation`
- `correction_attempts`: `2`
- `error`: `Production correction failed: maximum_correction_attempts_reached`
- `notion_delivery_duration_seconds`: `null`

## Attempt comparison

All three storyboards had six scenes and total duration of 60 seconds. The scene budgets were `[13, 17, 20, 17, 17, 17]` words for the scene durations `[8, 10, 12, 10, 10, 10]` seconds.

| Attempt | Scene word counts | Total words | Blocking violations | Structural | Production |
|---|---|---:|---|---|---|
| Initial | 23, 15, 17, 17, 16, 13 | 101 | Total 101/100; scene 1 23/13 | Pass | Fail |
| Correction 1 | 14, 14, 13, 15, 14, 12 | 82 | Scene 1 14/13 | Pass | Fail |
| Correction 2 | 14, 14, 13, 15, 14, 12 | 82 | Scene 1 14/13 | Pass | Fail |

Every attempt also received the non-blocking `PROD-ESTIMATE-001` warning. No scene-count, duration, source-quote or structural violations were introduced.

### Per-scene details

| Scene | Title | Duration | Budget | Initial | Correction 1 | Correction 2 |
|---:|---|---:|---:|---:|---:|---:|
| 1 | Introduction | 8s | 13 | 23 **fail** | 14 **fail** | 14 **fail** |
| 2 | Selecting Intelligent Auto mode | 10s | 17 | 15 pass | 14 pass | 14 pass |
| 3 | Composing the image | 12s | 20 | 17 pass | 13 pass | 13 pass |
| 4 | Adjusting zoom, if a zoom lens is attached | 10s | 17 | 17 pass | 15 pass | 15 pass |
| 5 | Focusing | 10s | 17 | 16 pass | 14 pass | 14 pass |
| 6 | Taking the photograph | 10s | 17 | 13 pass | 12 pass | 12 pass |

Estimated narration durations, in seconds, were:

- Initial: `10.62, 6.92, 7.85, 7.85, 7.38, 6.00`
- Correction 1: `6.46, 6.46, 6.00, 6.92, 6.46, 5.54`
- Correction 2: `6.46, 6.46, 6.00, 6.92, 6.46, 5.54`

These are word-count estimates, not measured speech durations.

## Scene-by-scene narration changes

| Scene | Initial narration | Correction 1 | Correction 2 |
|---:|---|---|---|
| 1 | “Let's learn how to take a photo with your Sony Alpha 7R III using Intelligent Auto mode. It's simple and perfect for beginners.” | “Let's learn to take a photo using Intelligent Auto mode on your Sony camera.” | “Let’s learn to take a photo using Intelligent Auto mode on your Sony camera.” |
| 2 | “First, turn the mode dial. Press its lock release button and select Intelligent Auto mode.” | “Turn the mode dial, press its lock release button, and pick Intelligent Auto mode.” | Same as correction 1. |
| 3 | “Next, compose your image. You can use the viewfinder or the monitor to see what you’re shooting.” | “Compose your image using either the viewfinder or monitor to see your shot.” | Same as correction 1. |
| 4 | “If your lens can zoom, turn the zoom ring to get closer or wider in your frame.” | “If your lens zooms, turn its ring to get closer or wider in the frame.” | Same as correction 1. |
| 5 | “Now, press the shutter button halfway to focus. When the focus light comes on, you’re ready.” | “Press the shutter button halfway to focus. When the focus light appears, you’re ready.” | Same as correction 1. |
| 6 | “Finally, press the shutter button all the way down to take your picture.” | “Press the shutter button all the way down to take the photo.” | Same as correction 1. |

Correction 1 reduced the total from 101 to 82 words and reduced scene 1 from 23 to 14 words, but it did not reach the 13-word scene budget. Correction 2 changed the title and the apostrophe in scene 1 but left all narration counts unchanged, so it did not address the remaining violation.

## Correction-request analysis

Both correction requests contained:

- The original source, including `source_id` `SONY-001` and the full source content.
- The original creative brief, including project ID `CREATIVE-005`, duration 60 seconds, learning objective and additional instructions.
- The previous generated storyboard.
- The selected `beginner_60s` profile, including the 100-word total limit, 13-word scene 1 budget, 130 WPM and two-attempt limit.
- Structured production feedback with exact measured and permitted values.

The feedback was sufficiently specific. For the initial response it explicitly said to reduce total narration from 101 to 100 words or fewer and scene 1 from 23 to 13 words or fewer. After correction 1, the second request correctly reported only the remaining scene 1 violation: 14 words versus 13.

The LLM addressed the total violation and substantially reduced narration. It partially addressed scene 1 but missed the budget by one word. It did not address the remaining scene 1 violation in correction 2. No new production or structural violations were introduced, and all source quotes remained valid.

## Confirmed observations and hypotheses

### Confirmed

- The initial response was structurally valid but failed production validation by one total word and ten scene-1 words.
- Correction 1 produced a structurally valid response and fixed the total narration limit, but scene 1 remained one word over budget.
- Correction 2 was structurally valid but had the same narration counts as correction 1; the remaining violation persisted.
- Both correction requests contained the profile, source, brief, previous storyboard and precise feedback.
- The controller correctly stopped after the configured two corrections.
- Notion delivery was blocked; no final output record or Notion response was written.

### Likely hypotheses

- The model optimized for natural-sounding beginner narration and stopped at a near-compliant sentence rather than applying the exact one-word reduction.
- The second revision may have treated the near-compliant response as acceptable or made only a stylistic title change because the remaining constraint was very small.
- The correction prompt communicated the constraint correctly, but it did not force an explicit per-scene word-count checklist before returning the response.
- Two attempts were insufficient for this particular near-boundary failure, although increasing the limit is not recommended without further controlled evidence.

## Comparison with earlier creative records

| Record | Scene counts | Total words | Blocking pattern |
|---|---|---:|---|
| `CREATIVE-001` | 28, 33, 29, 22, 24, 19 | 155 | Total violation and all six scene budgets exceeded |
| `CREATIVE-004` | 22, 16, 17, 16, 19, 13 | 103 | Total violation and scene 1 exceeded |
| `CREATIVE-005` initial | 23, 15, 17, 17, 16, 13 | 101 | Total violation and scene 1 exceeded |
| `CREATIVE-005` after correction 1/2 | 14, 14, 13, 15, 14, 12 | 82 | Only scene 1 remained one word over |

CREATIVE-005 was closer to compliance than both earlier records and the correction loop materially improved it, but it still could not pass the deterministic scene-level gate.

## Recommended improvements

These are proposals only; none were implemented during this analysis:

1. Add an explicit machine-readable per-scene correction checklist to the revision prompt, including current count, budget, required maximum and a required self-check result.
2. Emphasize that every scene budget is a hard limit, including a one-word overage.
3. Consider a deterministic preflight summary in the correction request that lists all scene counts and budgets, not only failing scenes.
4. Preserve a distinct correction-attempt validation summary for human review, while retaining the current raw request and response evidence.
5. Investigate whether the revision response is being reused too conservatively after near-compliance; this is a hypothesis requiring more controlled experiments.

Do not manually truncate narration or relax the production constraints.

The failed experiment remains preserved. This analysis added only this report and did not modify application code, historical run evidence, credentials or external systems.
