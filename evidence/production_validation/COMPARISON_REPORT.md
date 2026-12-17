# Historical Production Validation Comparison

Validated with `.venv/bin/python`, the existing `FinalOutputRecord` model and the actual independent production validator on 2026-12-17.

## Validator review

No material discrepancies were found between the implemented validator and the approved production contract. It enforces the configured six-scene/60-second profile, 100-word total limit, Decimal floor budgets at 130 WPM with 20% reserved time, strict profile values, structured errors, and a non-blocking estimate warning. It does not mutate records or implement correction retries.

One intentional interface detail is that a raw `StoryboardResponse` must receive `creative_brief_duration_seconds` explicitly because that model does not carry the original duration. These historical `FinalOutputRecord` objects provide the duration through their validated `duration_seconds` field.

## Results

| Record | Scenes | Total duration | Total narration | Result | Errors |
|---|---:|---:|---:|---|---:|
| `CREATIVE-001` | 6/6 | 60/60 seconds | 155/100 words | Fail | 7 |
| `CREATIVE-004` | 6/6 | 60/60 seconds | 103/100 words | Fail | 2 |

Both records received the non-blocking `PROD-ESTIMATE-001` warning. The warning states that narration duration is estimated from word count and is not measured speech duration.

Per-scene results, structured violations and warnings are saved in:

- `CREATIVE-001_validation.json`
- `CREATIVE-004_validation.json`

In those files, a positive `surplus` means words over the scene budget, `remaining_capacity` means unused permitted words, and `exact_limit` means the scene is exactly at its budget.

## Historical count comparison

The actual validator counts exactly match the counts documented previously:

| Record | Previously documented counts | Actual validator counts | Difference |
|---|---|---|---|
| `CREATIVE-001` | 28, 33, 29, 22, 24, 19 | 28, 33, 29, 22, 24, 19 | None |
| `CREATIVE-004` | 22, 16, 17, 16, 19, 13 | 22, 16, 17, 16, 19, 13 | None |

No historical storyboard content was rewritten.

## Record integrity

The original output records remained unchanged during validation. SHA-256 hashes before and after the operation were identical:

- `CREATIVE-001`: `8515076f8440f602ccda6e16d6604fd97747459fda161ec7112d2715d9e8825a`
- `CREATIVE-004`: `6838fb9fd76c9f0b91e8393aefeb5b2e3ce7cbb2b0b998fd58b37ac2528731b9`
