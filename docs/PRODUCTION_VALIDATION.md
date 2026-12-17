# Production Validation Contract

**Project:** AI Content & Storyboard Studio
**Version:** 1.1
**Status:** Approved design; selectable V2 pipeline integration implemented, live use pending approval
**Scope:** V2 production validation for the beginner tutorial experiment

## 1. Purpose

Structural validation confirms that a storyboard has the required fields, valid category values, sequential scene numbers, valid source quotes and a duration that matches the requested input. It does not confirm that the result is practical to produce or narrate within the intended time.

This document defines a deterministic production-validation layer that runs after existing structural validation and before delivery to Notion. It supplements the existing contracts; it does not replace or silently change them.

The initial settings are an experiment for a six-scene, 60-second beginner tutorial. They are configurable and are not universal requirements for every future storyboard format, audience or duration.

## 2. Initial production profile

The initial profile is:

| Parameter | Initial value | Meaning |
|---|---:|---|
| `required_scene_count` | `6` | The storyboard must contain exactly six scenes. |
| `required_total_duration_seconds` | `60` | The sum of scene durations must be exactly 60 seconds. |
| `maximum_total_narration_words` | `100` | Narration across all scenes must contain no more than 100 words. |
| `target_words_per_minute` | `130` | Estimated speaking speed used for scene budgets. |
| `reserved_time_fraction` | `0.20` | Twenty percent of each scene is reserved for pauses, actions, transitions and other non-narration time. |
| `maximum_correction_attempts` | `2` | Maximum automatic revisions after the initial generation. |

The production profile must be selected before validation. The configured total duration must match the creative brief's `duration_seconds`; otherwise validation stops with a configuration error rather than silently overriding the brief.

### 2.2 Selecting a profile

Production validation is opt-in. The current named profile is `beginner_60s`, selected from the integration CLI:

```bash
.venv/bin/python -m src.integration examples/input_valid.json --production-profile beginner_60s
```

Without `--production-profile`, the existing workflow remains unchanged and does not run production validation or automatic correction. Unknown profile names, invalid profile values and duration mismatches are rejected after local input validation but before Notion initialization or an LLM call. The selected profile is recorded in `07_production_profile.json`.

### 2.1 Valid configuration ranges

The following ranges are inclusive unless stated otherwise:

| Parameter | Valid range | Rationale |
|---|---|---|
| `required_scene_count` | Integer `1` or greater | A production storyboard needs at least one scene. |
| `required_total_duration_seconds` | Integer `1` or greater | A production duration must be positive. |
| `maximum_total_narration_words` | Integer `0` or greater | A silent or primarily visual storyboard may have a zero-word limit. |
| `target_words_per_minute` | Number greater than `0` and no greater than `300` | Prevents zero/negative budgets and implausibly high configured speaking rates. |
| `reserved_time_fraction` | Number from `0` inclusive to less than `1` | The fraction must leave some time available for narration. |
| `maximum_correction_attempts` | Integer from `0` through `10` | Allows correction to be disabled while preventing an unbounded retry loop. |

Configuration values must use their declared numeric types. Strings such as `"60"` must not be silently converted. A profile with invalid values is a blocking configuration error and must not be used to validate or deliver a storyboard.

## 3. Scene narration budget

Each scene receives a deterministic maximum narration budget:

```text
floor(scene_duration_seconds
      * (1 - reserved_time_fraction)
      * target_words_per_minute
      / 60)
```

For the initial profile, the budget is `floor(scene_duration_seconds * 0.80 * 130 / 60)`. For example, a 10-second scene has a budget of 17 words. The calculation is performed independently for every scene and is not rounded up. A scene passes only when its narration word count is less than or equal to its calculated budget.

The total narration rule and every scene-level budget rule must pass. A storyboard cannot compensate for one overlong scene by having unused words in another scene.

### 3.1 Deterministic word-counting convention

The validator counts narration text only; it does not count visual direction, on-screen text, scene titles, warnings or source quotes.

Counting is defined as follows:

1. Read the narration as Unicode text and normalize curly apostrophes (`’`) to the straight apostrophe (`'`) for counting.
2. Scan left to right. A word token is a contiguous run of letters and/or digits.
3. An apostrophe or hyphen counts as part of the same token when it is between two alphanumeric characters. Therefore `you'll` counts as one word and `twenty-first` counts as one word.
4. Product names and mixed alphanumeric tokens count as one token when there are no separators, such as `A7R` or `4K`.
5. A number counts as one token. A decimal number such as `2.8` counts as one token; punctuation that is not part of a numeric decimal separates tokens.
6. All other punctuation, whitespace, line breaks and symbols separate tokens and do not count. Empty narration therefore has a count of zero.

This convention is intentionally simple and deterministic. The implementation uses one shared counting function for total and scene-level checks so that the two rules cannot disagree. The initial implementation uses an English-first estimator with configurable speaking speed; measured speech duration and TTS remain deferred.

## 4. Deterministic validation rules

Rules are evaluated only after the existing structural validation succeeds. A production-validation run uses the following identifiers:

| Rule ID | Rule | Blocking condition |
|---|---|---|
| `PROD-CONFIG-001` | Configuration validity and brief compatibility | Any parameter is outside its valid range, has the wrong type, or configured duration differs from the creative brief duration. |
| `PROD-SCENE-001` | Exact scene count | The number of scenes is not exactly `required_scene_count`. |
| `PROD-DURATION-001` | Exact total scene duration | The sum of all scene durations is not exactly `required_total_duration_seconds`. |
| `PROD-NARRATION-TOTAL-001` | Maximum total narration | The deterministic total word count is greater than `maximum_total_narration_words`. |
| `PROD-NARRATION-SCENE-001` | Maximum narration per scene | A scene's word count is greater than that scene's calculated budget. |

All listed violations are blocking production errors. They prevent delivery to Notion. Existing structural failures remain blocking and must be reported by the existing validation layer; they are not reclassified as production warnings.

The validator should also emit a non-blocking warning, for example `PROD-ESTIMATE-001`, stating that narration timing is estimated from word count and target speaking speed. This warning does not make the overall production result fail, but it ensures that downstream users do not mistake the estimate for measured speech duration.

## 5. Structured validation result

The validator returns a result with this shape. The Python model uses `corrective_feedback` for the corrective-feedback field, and all fields are suitable for later structured JSON delivery to the LLM:

```json
{
  "passed": false,
  "violations": [
    {
      "rule_id": "PROD-NARRATION-SCENE-001",
      "scene_number": 2,
      "expected": {"maximum_words": 20},
      "actual": {"word_count": 33, "duration_seconds": 12},
      "message": "Scene 2 contains 33 narration words but its deterministic budget is 20.",
      "corrective_feedback": "Shorten scene 2 narration to 20 words or fewer while preserving the learning objective and source-grounded meaning.",
      "severity": "error"
    }
  ],
  "warnings": [
    {
      "rule_id": "PROD-ESTIMATE-001",
      "scene_number": null,
      "expected": {"status": "estimated"},
      "actual": {"target_words_per_minute": 130},
      "message": "Narration timing is estimated from word count; it is not measured speech duration.",
      "feedback": "Confirm pacing and pauses during human editorial review.",
      "severity": "warning"
    }
  ]
}
```

`passed` is true only when there are no `severity: "error"` results. Warnings do not block delivery. Each result must include a rule identifier, an affected scene number when applicable (otherwise `null`), an expected value or limit, an actual value, clear corrective feedback and a severity of `error` or `warning`.

For a scene-count or total-duration failure, `scene_number` is `null` unless a specific scene can be identified without ambiguity. A total narration failure has `scene_number: null`; the scene-level rule may additionally report each affected scene.

## 6. Validation order and delivery boundary

The intended V2 boundary is:

1. Validate the original input using the existing input contract.
2. Perform the existing duplicate check before calling the LLM.
3. Generate the storyboard.
4. Perform existing structural and source-quote validation.
5. Perform deterministic production validation using the selected profile.
6. Reject the result if any blocking production error exists.
7. Perform final output validation and retain the existing Notion duplicate check immediately before page creation.
8. Deliver to Notion only when all blocking validations pass.

Production validation must not alter the original source, creative brief, learning objective, identifiers, source quotes or Python-owned metadata. It evaluates the generated storyboard and produces feedback; it does not become a second creative author.

## 7. Implemented bounded automatic correction workflow

The implemented correction design is deliberately bounded:

1. Generate the initial storyboard.
2. Run existing structural validation.
3. Run deterministic production validation.
4. If production validation fails, provide precise rule-specific feedback to the LLM.
5. Validate the revised output structurally and then against the production rules again.
6. Stop after at most `maximum_correction_attempts` revisions; the initial generation is not counted as a correction attempt.
7. Deliver to Notion only if all blocking validations pass.
8. Preserve evidence of the initial generation, every correction request, every response, every validation result and the final delivery decision.
9. If validation still fails, stop safely and report the remaining violations. Do not create a Notion page.

Correction feedback identifies the rule, scene, measured value, permitted limit and requested change. It is sent as structured JSON. The LLM must preserve the original source, creative brief, learning objective and Python-owned metadata. The system must not silently truncate narration, manually rewrite generated content or weaken a limit to force a pass.

The correction loop must also re-run structural and source-quote validation after every revision. A revision that fixes word count but introduces an invalid quote, invalid category or incorrect duration remains rejected.

The controller retains complete revision request payloads in memory before invoking the revision function, protecting evidence from mutation by an injected or live adapter. The integration persists those payloads and all attempt results before deciding whether delivery is permitted.

### 7.1 Persistent correction evidence

Production-enabled runs extend the existing atomic, exclusive evidence directory with:

| File | Contents |
|---|---|
| `07_production_profile.json` | Selected profile, name and validation status. |
| `08_production_attempts.json` | Every generated storyboard, structural result, production result, corrective feedback, attempt number, termination reason and complete application-level revision requests. |
| `08_correction_llm_request_N.json` | Credential-free application-level OpenAI correction request, when the live adapter is used. |
| `09_correction_llm_response_N.json` | Sanitized correction response evidence, when available. |

Failed correction runs persist these artifacts and `06_run_summary.json`, but never create `04_output_record.json` or a Notion page. Credentials, authorization headers and SDK configuration are not written to evidence.

## 8. Compatibility with existing records and contracts

This document does not change `contracts.md`, the existing Pydantic models, historical experiment records or V1 behavior. It adds a V2 production gate after structural validation.

The existing validator already enforces several related conditions: positive scene durations, sequential scene numbers, exact duration against the requested input, required scene fields and source-quote traceability. The new layer should reuse those validated values rather than duplicate or reinterpret structural checks.

The initial profile is intentionally stricter than the existing contracts. The contract permits any positive requested duration and any positive number of scenes for a successful response; the initial production profile requires exactly six scenes and 60 seconds. Existing examples with other durations remain contract-valid but are not valid under this particular production profile unless a compatible profile is selected.

The historical `CREATIVE-001` and `CREATIVE-004` output records are unchanged. Under the initial profile, both have six scenes totaling 60 seconds, but neither passes narration constraints:

| Record | Scene narration word counts | Scene budgets | Total | Result |
|---|---|---|---:|---|
| `CREATIVE-001` | 28, 33, 29, 22, 24, 19 | 17, 20, 20, 13, 13, 17 | 155 | Fails total and scene limits |
| `CREATIVE-004` | 22, 16, 17, 16, 19, 13 | 13, 17, 17, 17, 19, 19 | 103 | Fails total and scene 1 limit |

These results demonstrate why structural validity is not sufficient for production readiness. They are historical evidence only; this document does not rewrite or reclassify those records.

## 9. Limitations and required human review

The calculated narration budgets estimate timing. They do not measure a person's actual speech duration, including pronunciation, emphasis, pauses, breathing, demonstrations, accessibility pacing or language-specific timing. A storyboard that passes the word-count rules may still run long or short in a real recording.

Passing production validation does not establish factual accuracy, source interpretation, creative quality, visual clarity, accessibility, safety, legal suitability or actual filmability. It also does not verify that the proposed shots can be captured with the available equipment or location.

Human editorial review remains required before publication or recording. Reviewers should confirm source-grounded meaning, practical demonstrations, narration pacing, visual feasibility and the learning objective.

## 10. Approved implementation decisions

- The first implementation is English-first narration estimation with configurable speaking speed.
- There is no minimum narration requirement.
- Warnings are retained in run evidence when integration is implemented.
- Future correction feedback will use structured JSON; the correction loop itself is not implemented in this step.
- Measured speech duration and TTS are deferred.

## 11. Unresolved decisions for future review

- Whether future profiles should support languages with materially different speaking rates, or whether `target_words_per_minute` is sufficient for the first implementation.
- Whether a future validator should add a minimum scene budget or minimum narration amount; neither is part of this proposal.
- Whether warnings should be persisted in the Notion page body, in run evidence only, or in both places.
- Whether correction feedback should be sent as a separate structured field or embedded in the existing LLM request format.
- Whether an optional measured-duration review step should be added later; it is outside this deterministic validation layer.

The selectable validator and bounded correction controller are integrated into the V2 pipeline. Approval remains required before any live production run; the initial profile is not imposed on runs without explicit selection.
