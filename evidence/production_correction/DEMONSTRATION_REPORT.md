# Offline Production Correction Demonstration

Validated on 2026-12-17 with `.venv/bin/python`, the CREATIVE-004 source and creative brief from `01_input.json`, the historical output from `04_output_record.json`, and the actual bounded correction controller.

All revision responses were synthetic offline test data. No live LLM, OpenAI API, Notion API or credentials were used.

## Contract compatibility review

The controller is compatible with the approved production-validation contract for this demonstration:

- It performs structural and source-quote validation before production validation.
- It sends revisions only when blocking production violations exist.
- Warnings alone do not trigger a revision.
- It preserves the original source and creative brief through copied structured revision requests.
- It re-validates every revised storyboard before acceptance.
- It stops safely on structural failure, revision exceptions and exhausted attempts.
- It does not truncate narration, relax limits or rewrite generated content.

No material application defect was discovered, so application code was not modified.

## Initial historical result

CREATIVE-004 is structurally valid with six scenes totaling 60 seconds. Its initial production violations are:

- `PROD-NARRATION-TOTAL-001`: 103 words, maximum 100.
- `PROD-NARRATION-SCENE-001`: scene 1 has 22 words, budget 13.

Each scenario received the non-blocking `PROD-ESTIMATE-001` warning.

## Scenarios

| Scenario | Synthetic revision behaviour | Revision calls | Final result | Termination |
|---|---|---:|---|---|
| A | First synthetic revision passes production validation | 1 | Accepted | `accepted_after_correction` |
| B | Two synthetic revisions repeat the failing historical storyboard | 2 | Rejected | `maximum_correction_attempts_reached` |
| C | First synthetic revision contains an invalid source quote | 1 | Rejected | `revised_structural_validation_failed` |

Each JSON file contains the complete controller result, ordered attempt history, generated storyboard evidence, production validation results, corrective feedback and captured revision request payloads.

## Integration issues to resolve before pipeline use

1. The controller currently keeps revision request payloads in the caller's memory; pipeline integration must persist sanitized request/response evidence without credentials.
2. The integration layer must rebuild the final output record from the original validated input and accepted storyboard so Python-owned identifiers, metadata and the learning objective cannot be replaced by a revision.
3. The live revision adapter must map API failures, malformed structured output and timeouts to the controller's safe termination path and preserve the attempt history.
4. Notion delivery must remain after final structural and production validation, with the existing duplicate check retained immediately before creation.

No historical storyboard content was changed.
