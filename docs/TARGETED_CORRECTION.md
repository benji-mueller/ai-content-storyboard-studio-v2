# Targeted Automatic Correction Contract

**Project:** AI Content & Storyboard Studio
**Version:** 1.0 proposal
**Status:** Approved design; targeted strategy implemented, live use pending approval
**Scope:** Optional targeted narration correction for V2 production validation

## 1. Purpose and motivation

CREATIVE-005 showed that the existing full-storyboard correction strategy can make substantial progress without reaching deterministic compliance. The initial response contained 101 narration words and a 23-word scene 1 against a 13-word budget. Correction 1 reduced the total to 82 words but left scene 1 at 14 words. Correction 2 did not change the narration counts, so the run stopped safely after the existing two-attempt limit.

This document defines an optional targeted strategy for narration-only violations. It does not change the existing production limits, structural contracts, source-quote rules, correction limit or human-review requirement.

## 2. Correction strategies

### 2.1 Existing full-storyboard strategy

The current strategy remains the compatibility baseline:

1. Send the original source, creative brief, previous full storyboard, selected profile and structured production feedback to the LLM.
2. Request a revised complete storyboard.
3. Revalidate the complete response structurally and against all production rules.
4. Accept only when every blocking rule passes.
5. Stop after the configured maximum of two correction attempts.

Existing clients and workflows that use full-storyboard correction retain this behavior. The strategy remains appropriate when scene count, scene duration, visual direction, shot type, source quotes or multiple non-narration fields require revision.

### 2.2 Optional targeted narration strategy

The targeted strategy is selected explicitly with `--correction-strategy targeted_narration`. The default remains `full_storyboard`. Targeted correction requires an active production profile and is applicable only when:

- Structural validation has passed.
- The blocking production violations are limited to total narration and/or scene narration budgets.
- No scene-count, total-duration, profile-compatibility or other non-narration violation exists.

The targeted strategy requests replacement narration for selected scene numbers rather than a new full storyboard. Python owns the selection, merge and validation. The LLM supplies only replacement narration strings.

Targeted correction must never be silently substituted for full-storyboard correction. The selected strategy and every strategy transition must be recorded in evidence.

## 3. Conservative correction targets

The hard production limits remain unchanged and authoritative. The proposed revision target is a conservative request target:

```text
target_words = floor(hard_word_budget * 0.85)
```

For the initial profile, the resulting scene targets are:

| Scene duration | Hard budget | Conservative target |
|---:|---:|---:|
| 8 seconds | 13 | 11 |
| 10 seconds | 17 | 14 |
| 12 seconds | 20 | 17 |
| 11 seconds | 19 | 16 |

The target is guidance for the revision request, not a replacement constraint. Python continues to accept narration at or below the existing hard budget and rejects narration above it. A response at 13 words for an 8-second scene passes the production validator even though the proposed correction target is 11.

The 85% target is rounded down with the same deterministic integer floor convention as the production validator. It is never used to relax a hard limit, create an automatic hidden attempt or justify manual truncation.

## 4. Minimal targeted response contract

The targeted LLM response contains only scene numbers and replacement narration:

```json
{
  "replacements": [
    {
      "scene_number": 1,
      "narration": "Learn to take your first photo with Intelligent Auto mode."
    }
  ]
}
```

The response contract is strict:

- The top-level object must contain `replacements` and no unrelated fields.
- `replacements` must be an array.
- Each replacement must contain one positive integer `scene_number` and one string `narration`.
- Scene numbers must be unique and must exactly match the expected target set for that attempt.
- Unexpected scene numbers, duplicate replacements and missing expected replacements are blocking errors.
- No scene title, duration, shot type, visual direction, on-screen text, source quote, status or metadata may be returned for merge.
- The replacement text is data. It is not treated as an instruction to change any other field.

Empty or whitespace-only replacement narration is rejected. The existing storyboard contract still has no minimum narration requirement for already generated content; this targeted response contract is intentionally stricter to avoid plans that can only pass by deleting narration.

## 5. Target selection

### 5.1 Individual scene violations

For every scene-level narration violation, Python includes that scene in the expected target set. The request states:

- Scene number.
- Current deterministic word count.
- Hard word budget.
- Conservative target.
- Number of words over the hard budget.
- Required preservation of factual meaning and the learning objective.

Non-targeted scenes are not requested for revision.

### 5.2 Total narration violation with scene budgets already satisfied

When total narration exceeds the overall maximum but every scene is within its individual budget, no scene has a scene-level violation. The total rule still requires correction and must not be ignored.

The targeted strategy selects scenes deterministically:

1. Calculate the conservative total target as `floor(maximum_total_narration_words * 0.85)`. For the initial profile this is 85 words; the hard total limit remains 100.
2. Sort narration-bearing scenes by descending word count, then ascending scene number for ties.
3. Select the smallest prefix whose requested reductions can bring the estimated total to the conservative total target. If the estimate cannot identify a sufficient prefix, select all narration-bearing scenes.
4. Request replacements for exactly that selected set, with each selected scene's hard budget and conservative scene target included.

The result is accepted only against the unchanged hard total limit of 100 words. If the merged result remains above 100, it fails and may consume the next allowed correction attempt. The system must not claim that all scenes pass merely because their individual budgets pass.

### 5.3 Simultaneous total and individual violations

The initial target set is the union of:

- Every scene exceeding its individual hard budget.
- Additional highest-word-count scenes required to address the total narration violation under the deterministic selection rule above.

If the union's merged result still violates the total limit, the next attempt recalculates the target set from the newly validated storyboard. A scene that was previously targeted may be targeted again. A scene that was not targeted must remain unchanged unless it becomes part of the newly calculated target set. If the conservative total cannot be achieved without empty narration, Python allocates the lowest permitted non-empty targets and reports whether the hard total is still achievable; it never silently empties a scene.

## 6. Merge and preservation rules

Python creates an independent deep copy of the previous structurally validated storyboard. It then applies only the accepted replacement narration values for the expected scene numbers.

The merge must preserve exactly:

- All non-targeted narration.
- Scene numbers and ordering.
- Scene durations.
- Scene titles.
- Visual directions.
- Shot types.
- On-screen text.
- Source quotes.
- Storyboard status and warnings, subject to the existing output contract.
- The original source, creative brief, identifiers, Python-owned metadata and learning objective in the surrounding workflow.

After merging, Python must verify that no unauthorized field changed. The replacement response cannot directly modify the source, brief, metadata or any storyboard field other than narration for an expected target scene.

The complete merged storyboard is then revalidated:

1. Existing structural validation, including scene sequencing and exact source-quote matching.
2. Existing contextual validation against the original input.
3. Deterministic production validation, including both total and individual narration limits.

No partially merged or structurally invalid storyboard may be accepted or delivered to Notion.

## 7. Invalid, incomplete and no-progress responses

The following are blocking targeted-correction failures:

- Invalid JSON or a response that does not match the minimal schema.
- Unexpected scene numbers.
- Duplicate scene replacements.
- Missing replacement for an expected target scene.
- Empty or invalid narration when disallowed by the implementation schema.
- An unauthorized field change detected during merge.
- A source quote, scene duration, scene count or other structural field changed after merge.
- A merged storyboard that remains in violation after the allowed attempt.

A no-progress response is one whose targeted narration values are unchanged, or whose merge does not reduce the measurable remaining narration-violation excess. Python checks for successful validation before applying no-progress termination. If the merged storyboard passes, it is accepted even when the change was small. If it remains invalid and the violation measure does not decrease, the attempt is recorded and correction terminates immediately; it still counts toward the shared maximum of two attempts.

If a targeted strategy encounters a scene-count or duration violation, narration-only correction is not applicable. The system stops with `targeted_correction_not_applicable`; it does not automatically fall back to full-storyboard correction, ignore the violation or deliver the storyboard.

## 8. Correction requests and evidence

Every attempt retains:

- Strategy name: `full_storyboard` or `targeted_narration`.
- Attempt number, with the initial generation as attempt 0.
- Original source and creative brief references.
- Original learning objective and Python-owned metadata references.
- Previous storyboard.
- Selected target scene numbers and hard/conservative budgets.
- Structured production violations and corrective feedback.
- Exact application-level request payload.
- Exact structured LLM response, when available.
- Merge result and changed-field report.
- Complete merged storyboard.
- Structural validation result.
- Production validation result.
- Acceptance decision and termination reason.

Evidence remains sanitized and uses the existing atomic, exclusive evidence-writing behavior. Credentials, authorization headers and sensitive SDK configuration must never be persisted. Failed attempts retain evidence and cannot create a Notion page.

## 9. Bounded workflow

The maximum remains exactly two correction attempts after the initial generation:

1. Generate and structurally validate the initial storyboard.
2. Run production validation.
3. If it passes, deliver the draft after final validation.
4. If it fails, select the explicitly configured strategy and construct one structured correction request.
5. Merge targeted replacements or validate the returned full storyboard.
6. Re-run complete structural and production validation.
7. Accept and deliver only when all blocking rules pass.
8. Stop after two correction attempts, or earlier for configuration errors, invalid responses, structural failures, no-progress responses or revision exceptions.

Warnings never trigger correction and never override a blocking failure. Notion delivery remains after all validation and the existing destination duplicate check. Successful records remain drafts requiring human editorial and factual review.

## 10. Offline testing plan

The implementation should add offline tests for:

- One failing narration scene and one successful targeted replacement.
- Multiple failing narration scenes with exact target-set enforcement.
- Total narration violation while individual scene budgets pass.
- Simultaneous total and individual violations.
- Conservative target calculation, including floor boundaries.
- Preservation of unchanged narration and every non-narration field.
- Unexpected, duplicate and missing replacement entries.
- Unauthorized field changes and invalid merged storyboards.
- No-progress corrections.
- Successful targeted correction.
- Exhausted two-attempt correction.
- Blocked Notion delivery after failure.
- Full-storyboard backward compatibility.
- CREATIVE-005 evidence as a planned offline regression fixture.

All tests must use simulated LLM and Notion boundaries. No historical evidence should be rewritten.

## 11. CREATIVE-006 stopping point

After implementation and offline testing, conduct one controlled live CREATIVE-006 experiment using the same model, source, creative brief and production constraints. The experiment must record its outcome whether it succeeds or fails.

CREATIVE-006 is the stopping point for correction optimization today. Do not run repeated live optimization experiments after it. The project then moves to visual storyboard production and narration generation. A live run requires explicit approval and must not be performed as part of this design task.

## 12. Unresolved design decisions

- Whether targeted narration correction should be selected by a named profile option, a separate correction-strategy option, or a future profile field.
- Whether empty replacement narration should be permitted under the existing no-minimum-narration contract.
- Whether total-only violations should target the conservative total of 85 words or use a less aggressive deterministic allocation across selected scenes.
- Whether a targeted response may contain zero replacements when the validator reports only warnings; the proposed behavior is no correction request.
- Whether an LLM self-reported word count should be recorded as advisory evidence only; Python counting remains authoritative.
- Whether the full and targeted strategies should share one correction-attempt counter; the proposed behavior is one shared maximum of two, with no hidden targeted sub-attempts.

The targeted strategy is implemented as an explicit opt-in alongside the existing full-storyboard strategy. The design remains subject to offline regression testing and one approved CREATIVE-006 live experiment; no live experiment is part of this implementation step.
