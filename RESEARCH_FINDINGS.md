# Research Findings and Learning Notes

**Project:** AI Content & Storyboard Studio
**Project phase:** Days 1–4, Week 3
**Purpose:** Preserve the reasoning, engineering discoveries and research questions behind the implementation so the project can be understood and revisited later.

This document is thematic rather than chronological. The detailed observation record remains in [OBSERVATIONS.md](OBSERVATIONS.md), while the future backlog remains in [FUTURE_DEVELOPMENT.md](FUTURE_DEVELOPMENT.md).

Supporting documentation: [illustration index](docs/ILLUSTRATION_INDEX.md) and [verification history](docs/VERIFICATION_HISTORY.md).

## Contents

- [1. Research purpose and methodology](#1-research-purpose-and-methodology)
- [2. Incremental AI-assisted development and independent verification](#2-incremental-ai-assisted-development-and-independent-verification)
- [3. System contracts and trust boundaries](#3-system-contracts-and-trust-boundaries)
- [4. Deterministic Python versus generative AI](#4-deterministic-python-versus-generative-ai)
- [5. AI reliability and factual grounding](#5-ai-reliability-and-factual-grounding)
- [6. Automated testing and regression protection](#6-automated-testing-and-regression-protection)
- [7. Concrete engineering case studies](#7-concrete-engineering-case-studies)
- [8. API integration and duplicate prevention](#8-api-integration-and-duplicate-prevention)
- [9. Security, privacy and evidence collection](#9-security-privacy-and-evidence-collection)
- [10. Performance and efficiency measurements](#10-performance-and-efficiency-measurements)
- [11. Educational and creative quality](#11-educational-and-creative-quality)
- [12. Open research questions](#12-open-research-questions)
- [13. Technical concepts encountered](#13-technical-concepts-encountered)
- [14. Documentation as a parallel engineering activity](#14-documentation-as-a-parallel-engineering-activity)
- [15. Practical lessons for future projects](#15-practical-lessons-for-future-projects)
- [16. Glossary of technical concepts](#16-glossary-of-technical-concepts)
- [Research integrity note](#research-integrity-note)

## 1. Research purpose and methodology

The project investigates a small, controlled use of AI: transforming local factual source material and a creative brief into a structured educational storyboard, then delivering a validated draft to Notion.

The research method is deliberately practical:

- Define contracts before implementation.
- Separate deterministic Python responsibilities from generative AI responsibilities.
- Build components incrementally.
- Review generated code and tests independently.
- Use local fixtures and mocks before external requests.
- Preserve live and failed-run evidence.
- Record limitations instead of turning a successful example into a general claim.

The observations distinguish direct live results, confirmed defects, design decisions, potential limitations and untested hypotheses. The project has not measured total human production time, monetary savings or comparative model performance. Clean-environment reproduction has now been verified offline; remote CI execution remains pending.

## 2. Incremental AI-assisted development and independent verification

The application was developed in small steps: contracts and boundaries first, then input validation, output validation, the LLM transformation, the Notion client, orchestration, evidence collection and permanent tests. Each component was reviewed and tested before being connected.

This approach may make defects easier to localize and may improve maintainability and human understanding. It is a methodological choice, not proof that incremental supervised development is faster or better than autonomous or single-prompt generation. That comparison is future research in [F25](FUTURE_DEVELOPMENT.md).

The workflow itself also evolved. Individual terminal commands were first run and copied manually. Related checks were later combined into reusable command blocks, longer output was redirected into temporary files, and application evidence became automatic. These changes are intended to reduce repetitive work while preserving independent verification (O30, O32, O33, O37, O52, O57).

![Incremental development and independent verification cycle](docs/diagrams/04-development-cycle.svg)

## 3. System contracts and trust boundaries

The three contracts define what crosses each system boundary:

- The input contract controls local JSON shape, required strings, allowed content format and strict positive integer duration.
- The LLM contract limits the transformation context and defines structured storyboard output.
- The output contract defines the Python-controlled final record, Notion mapping, duplicate rules and draft status.

Trust boundaries are important because source text, model output and destination responses have different risks. Python validates input before OpenAI, validates contextual output before Notion and keeps identifiers and original metadata under application control.

![End-to-end architecture and trust boundaries](docs/diagrams/01-system-architecture.svg)

## 4. Deterministic Python versus generative AI

The LLM creates narration, visual direction and audience-adapted storyboard ideas. Python controls identifiers, learning-objective preservation, duration arithmetic, validation, duplicate detection, API communication, evidence and error handling.

This division avoids asking the model to reproduce metadata that Python already owns. It also means that a creative model result cannot decide whether an assignment is a duplicate or whether a destination record is safe to create.

![Python versus LLM responsibilities](docs/diagrams/02-python-vs-llm.svg)

The structured response is checked at three levels:

1. Structural correctness: fields, types, allowed values and extra-field rejection.
2. Contextual correctness: duration totals, scene numbering and exact source substring checks.
3. Semantic correctness: factual accuracy, educational quality and production feasibility, which remain human responsibilities.

![Structural, contextual and semantic correctness](docs/diagrams/03-correctness-layers.svg)

## 5. AI reliability and factual grounding

The first live LLM response was rejected because scene 4 used a `source_quote` that was not an exact substring of the supplied source content. A later request using the same model, prompt and input passed validation. This shows why every response must be validated, but two requests do not establish a model failure rate (O06, O46).

Exact substring matching is useful traceability, not factual proof. The source content is a paraphrased extract, and a quote can be exact while other claims in the scene remain unsupported. A shorter phrase can also remain an exact substring after context or punctuation is removed (O04, O05, O56).

![Exact substring matching versus factual support](docs/diagrams/08-quote-support.svg)

Human review is required for factual claims, educational sequencing, visual implications and timing. For example, a shutter sound or automatic preview can be a creative editing choice but is not established camera behavior in the supplied source (O07, O08, O45).

## 6. Automated testing and regression protection

The permanent suite evolved through these verified milestones:

| Milestone | Result |
|---|---|
| Initial input suite | 78 passing tests |
| Refined input suite | 104 passing tests |
| Initial combined suite | 183 passing, 1 expected failure |
| Corrected combined suite | 199 passing, 0 failures, 0 expected failures |
| Latest independently verified full suite | 375 passed in 1.13 seconds, exit code 0 |
| Clean-environment reproduction | Codex: 375 passed in 2.70 seconds; independent verification: 375 passed in 1.06 seconds, exit code 0 |

The latest independent execution reported 199 passed in 0.18 seconds with exit code 0. Test quality matters more than count: a passing test that checks the wrong object or assumes the wrong substring semantics creates false confidence (O52, O57, O59).

Structured `ValidationError.errors()` assertions check field locations and error types without depending on unstable human-readable messages (O53). Strict `xfail` markers keep known defects visible and fail if the defect unexpectedly disappears; once UTF-8 handling was corrected, the marker was removed (O54, O58).

![Test suite evolution](docs/diagrams/07-test-evolution.svg)

**Simplified illustrative snippet — structured Pydantic error inspection:**

```python
errors = validation_errors(data)
assert_field_error(
    errors,
    ("scenes", 0, "duration_seconds"),
    "int_type",
)
```

The actual helper is in [`tests/test_output_validation.py`](tests/test_output_validation.py). It checks structured locations and error types instead of matching full display messages.

## 7. Concrete engineering case studies

### 7.1 Invalid live source quotation

**Original behavior:** The first live response contained a scene 4 quote that did not occur exactly in `source_content`.
**Discovery:** Contextual validation rejected the response and the diagnostic was improved to show the rejected quote with `repr()`.
**Correction:** The response was rejected before Notion. A subsequent request passed.
**Verification:** The successful response is preserved in [`evidence/day3_llm_response.json`](evidence/day3_llm_response.json) and the later run in [`evidence/runs/PROJECT-003-20261216T094023272450Z-443e73f1/`](evidence/runs/PROJECT-003-20261216T094023272450Z-443e73f1/).
**Lesson:** Creative output needs deterministic contextual checks and preserved evidence.

### 7.2 Exact quotation is not factual verification

**Original assumption:** A matching quote might appear to establish support for a scene.
**Finding:** The quote only proves that the string occurs in normalized input. It does not prove completeness, interpretation or factual accuracy of every claim.
**Current limitation:** No automated semantic fact checker exists in V1.
**Lesson:** Traceability and factual review are separate controls (O01, O04, O05, O56).

### 7.3 Duplicate detection before paid generation

**Original design:** Duplicate prevention was initially only considered near destination delivery.
**Correction:** The workflow checks `project_id` in Notion after input validation and before OpenAI, while the Notion client retains a second check before page creation.
**Evidence:** Test B detected `PROJECT-001`, made no OpenAI request and created no duplicate page.
**Lesson:** Early deterministic checks can avoid unnecessary external work, although two queries do not solve concurrent races (O09, O10, O11, O40).

![Duplicate detection before LLM execution](docs/diagrams/09-duplicate-before-llm.svg)

### 7.4 Destination schema compatibility

**Original risk:** The application uses exact Notion property names.
**Discovery:** `Duration (seconds)` was observed renamed to `Duration (sec)` during interface customization.
**Follow-up:** `python -m src.notion_client --schema-check` now performs one read-only GET and compares all 13 expected property names and types, including the required `video_tutorial` and `draft` options. Independent mocked tests cover compatible, incompatible and failed responses. An observed live terminal result reported 13/13 compatible properties, no missing or incorrect properties, no missing required options and exit code 0. The original private API response is not retained as public evidence.
**Lesson:** External schema verification is implemented as a standalone V1 preflight, not an automatic request in every paid workflow. Broader schema evolution and reconciliation remain future work (O48, F30).

![Notion schema compatibility and property renaming](docs/diagrams/11-notion-schema.svg)

### 7.5 Automatic evidence collection and sanitization

The integration creates a unique run directory and records only stages reached. It captures the application-level request representation, model response where available, final record, sanitized Notion response and a run summary with request state and metrics. Failure summaries are sanitized, and private Notion identifiers are not changed in the actual API response used by the application.

![Automatic evidence collection across workflow stages](docs/diagrams/10-evidence-crosscutting.svg)

Evidence writing can fail after an external page is created, so confirmed destination delivery is kept separate from complete local evidence collection (O22, O25). Pattern-based sanitization is conservative and is not a guarantee that every possible secret format is removed (O29, O38).

### 7.6 Incorrect mutation test

**Original test:** Snapshot original dictionary A, process actual validated input model B, then compare A.
**Problem:** Dictionary A was never passed through the functions under test, so a passing comparison was misleading. The original LLM response dictionary and the validated `StoryboardResponse` model are also distinct objects.

**Simplified illustrative snippet — original defective approach:**

```python
dictionary_a = copy.deepcopy(original_input_dictionary)
input_model_b = load_input_file(INPUT_PATH)
response_dictionary = load_response_dictionary(RESPONSE_PATH)
response_model = validate_llm_response(response_dictionary, input_model_b)

build_final_output(response_model, input_model_b)

assert original_input_dictionary == dictionary_a  # A was never processed
```

This is intentionally simplified: the loading helpers and test setup are omitted. It shows why comparing an untouched dictionary A does not establish that the actual model B was preserved.

**Correction:** Snapshot the actual `InputData` model after contextual validation and the actual `StoryboardResponse` model before final-output construction. Keep a separate snapshot of the original response dictionary.
**Lesson:** A test must identify the exact object whose behavior it claims to verify (O52, O59).

![Incorrect versus corrected mutation test](docs/diagrams/05-mutation-test.svg)

**Simplified illustrative snippet — corrected snapshots:**

```python
input_model = load_input_file(INPUT_PATH)
response = validate_llm_response(response_data, input_model)
input_before = copy.deepcopy(input_model.model_dump())
response_before = copy.deepcopy(response.model_dump())

build_final_output(response, input_model)

assert input_model.model_dump() == input_before
assert response.model_dump() == response_before
```

The input snapshot occurs after contextual validation and checks mutation during final-output construction. It does not claim to test mutation during the earlier contextual validation operation. The original response dictionary is separately compared with its own snapshot, while the validated `StoryboardResponse` model is checked independently. This project’s non-mutation check is not the established software-engineering technique called mutation testing, where test code is deliberately altered to assess whether tests detect the change (O69).

### 7.7 Invalid UTF-8 and regression testing

**Original behavior:** Invalid UTF-8 in an LLM response file raised an unhandled `UnicodeDecodeError` in the output CLI.
**Discovery:** A boundary test was marked as a strict expected failure.
**Correction:** The CLI now converts decode failures into a clear category and exit code 1 for both response and original input files.
**Verification:** The xfail was removed; the latest independently verified full suite reports 375 passed in 1.13 seconds with exit code 0.
**Lesson:** File boundaries deserve explicit tests, not only model tests (O54, O55, O58, O60, O63).

![UTF-8 failure discovery and regression testing](docs/diagrams/06-utf8-regression.svg)

**Simplified illustrative snippet — controlled decode handling:**

```python
try:
    response_text = path.read_text(encoding="utf-8")
except UnicodeDecodeError as error:
    raise OutputValidationError("Invalid UTF-8 in response file") from error
```

The actual implementation also handles missing and malformed files at the CLI boundary in [`src/output_validation.py`](src/output_validation.py). The retained regression tests are in [`tests/test_output_validation.py`](tests/test_output_validation.py).

**Simplified illustrative snippet — strict expected failure:**

```python
@pytest.mark.xfail(
    raises=UnicodeDecodeError,
    strict=True,
    reason="known CLI decoding gap",
)
def test_invalid_utf8_file_is_reported():
    assert output_validation.main() == 1
```

After the CLI correction, the `xfail` marker was removed and the same behavior became a normal passing regression test. This example describes the documented test lifecycle without inventing additional historical code.

### 7.8 Missing final scene-number validation

**Original defect:** `StoryboardResponse` enforced consecutive numbering, but `FinalOutputRecord` could accept duplicate, skipped, reversed or incorrectly starting scene numbers when validated directly.
**Correction:** The final-record validator now applies the same sequential numbering rule.
**Verification:** Direct final-record tests cover all four invalid patterns.
**Lesson:** Downstream boundaries require their own validation even when upstream validation usually runs first (O60, O62, O63).

**Simplified illustrative snippet — final boundary numbering:**

```python
expected_scene_number = 1
for scene in self.scenes:
    if scene.scene_number != expected_scene_number:
        raise ValueError("scene numbers must be sequential")
    expected_scene_number += 1
```

This rule is now applied by [`FinalOutputRecord`](src/output_validation.py), not only by the upstream storyboard response model.

### 7.9 Incorrect punctuation assumption

**Original test assumption:** Removing the final period would make a quote invalid.
**Finding:** The shortened value was still an exact substring, so accepting it was correct under the contract.
**Correction:** The test was changed to alter punctuation inside the quote, which is not an exact substring.
**Lesson:** Tests must model the literal contract rule, not an intuitive but stronger rule (O56, O57).

**Simplified illustrative snippet — substring semantics:**

```python
source = "Press the shutter button halfway to focus."
assert "Press the shutter button halfway to focus." in source
assert "Press the shutter button halfway to focus" in source  # still true
assert "Press the shutter button, halfway to focus." not in source
```

Removing the final period produces a shorter substring; changing punctuation inside the phrase does not. Neither result establishes factual support for other claims in the scene.

### 7.10 Required fields versus meaningful scene content

Scene fields such as narration, visual direction and on-screen text are required and strictly typed, but the current contract does not explicitly require them to be non-empty. Tests therefore do not impose that stricter rule. This is a contract ambiguity, not an implementation defect (O61, O62).

## 8. API integration and duplicate prevention

The live workflow used local JSON, Python, OpenAI and Notion. Test C delivered `PROJECT-003` with four scenes, preserved the learning objective and displayed source quotes in Notion. All successful records remain drafts for human review. The six required failure demonstrations are indexed in [`docs/EVIDENCE_INDEX.md`](docs/EVIDENCE_INDEX.md), which distinguishes live evidence, controlled simulations and automated tests.

The early duplicate test is a cost-avoidance control. The final check is a delivery-safety control. Neither guarantees protection against concurrent submissions, and no automatic page-creation retries are used.

## 9. Security, privacy and evidence collection

Credentials remain outside source, prompts and evidence. Evidence sanitizes private Notion URLs and identifiers while preserving useful storyboard properties. Security is layered rather than absolute: environment discipline, careful review, the implemented local pre-commit hook, Gitleaks, GitHub Push Protection and configured CI checks can complement one another (O15, O29, O51, F32). Remote CI execution remains pending.

![Proposed layered security architecture](docs/diagrams/13-security-layers.svg)

### Visual and conceptual verification of diagrams

The first diagram review showed why XML validity is insufficient. The duplicate diagram had a technically valid but incorrect branch, the execution chart used misleading relative proportions, and other diagrams contained clipped text, unintended fill, overlapping labels or symbols that were not reliably readable. These findings are recorded in O64–O66. A later rendered inspection of the updated main architecture diagram also exposed layout and conceptual issues despite successful XML validation; the diagram was corrected and requires another rendered review.

![Technical SVG validation versus visual review](docs/diagrams/14-validation-vs-visual-review.svg)

The corrected diagrams now use explicit geometry, readable text, proportional bars and clear implemented-versus-proposed labels. A local SVG renderer was not available in the development environment, so XML parsing was combined with manual source-level visual and conceptual review; rendered-image inspection remains a limitation.

## 10. Performance and efficiency measurements

The successful `PROJECT-003` run recorded:

- Requested model: `gpt-4.1-mini`.
- Returned model: `gpt-4.1-mini-2025-04-14`.
- Tokens: 953 input, 551 output, 1,504 total.
- OpenAI call: 7.217 seconds.
- Early duplicate check: 0.353 seconds.
- Notion delivery: 0.692 seconds.
- Total application execution: 8.341 seconds.

![Measured execution time distribution for PROJECT-003](docs/diagrams/12-execution-time.svg)

This is one measured application run, not a benchmark. It excludes source preparation, creative brief preparation, human review, corrections and the final summary write. It does not establish productivity improvements, cost savings or model reliability. Comparative work is tracked in F15, F24 and F25.

## 11. Educational and creative quality

Structural validity is not educational quality. Scene durations can sum correctly while narration is too dense, as suggested by the human review of scene 1 in Test C (O43). One scene can also require multiple production shots, while V1 deliberately uses one shot type per scene (O44).

Human review therefore remains responsible for factual grounding, audience suitability, educational sequencing, visual usefulness, narration feasibility and publication approval.

## 12. Open research questions

- Is incremental supervised development more effective than autonomous or single-prompt development? No comparative evidence yet (O30, O33, F25).
- Which models produce the best usable storyboards per unit cost and time? (O17, F24).
- Can narration feasibility be estimated without overstating confidence? (O43, F27).
- Should scenes contain a hierarchy of shots? (O44, F28).
- How should role-specific views support production without duplicating data? (O47, F29).
- How can destination schema compatibility be checked before paid generation? (O48, F30).
- How effective would automated secret scanning be in this repository? (O51, F32).

## 13. Technical concepts encountered

This section uses simplified illustrative snippets. They show the idea relevant to this project; omitted setup is intentional, so they should not be read as complete standalone programs.

### Data, objects and validation

- **Dictionaries and nested objects.** A dictionary maps names to values, and a nested dictionary can represent objects such as `{"source": {"source_id": "..."}}`. This is how JSON fixtures arrive before Pydantic validation. A common mistake is to assume that changing a nested value only affects the local variable that names it.
- **Object references and mutation.** Two variables can refer to the same mutable dictionary or list:

  ```python
  first = {"scenes": []}
  second = first
  second["scenes"].append("scene 1")  # first changes too
  ```

  This matters for preserving input and response data; the limitation is that equality checks are meaningless if they inspect an object that was never processed.
- **Shallow versus deep copies.** A shallow copy creates a new outer dictionary but can share nested objects; `copy.deepcopy(value)` recursively separates nested mutable values. The mutation case study and [diagram 16](docs/diagrams/16-shallow-vs-deep-copy.svg) use this distinction. Deep copies cost more and are not a substitute for testing the real object.
- **Pydantic models and `model_dump()`.** Pydantic turns validated dictionaries into typed models. `model_dump()` provides a dictionary snapshot for comparison or serialization. The project uses this in [`src/output_validation.py`](src/output_validation.py) and its tests; a dump is a snapshot, not a guarantee of semantic correctness.
- **Strict types versus automatic conversion.** `StrictInt` accepts an actual integer but rejects strings, floats and booleans even when they look convertible. This protects duration and scene-number contracts, though strictness does not determine whether a value is educationally sensible.
- **Structured validation errors.** `ValidationError.errors()` returns locations such as `("scenes", 0, "duration_seconds")` and machine-readable types such as `"int_type"`. Tests inspect these fields rather than brittle human messages in [`tests/test_output_validation.py`](tests/test_output_validation.py).
- **Exception handling and `UnicodeDecodeError`.** File reads can fail before model validation. A focused `try`/`except UnicodeDecodeError` converts invalid UTF-8 into a clear CLI failure in [`src/output_validation.py`](src/output_validation.py). Catching too broadly can hide unrelated defects, while catching too narrowly can expose tracebacks at a user boundary.

### Testing and boundaries

- **Pytest parametrization.** One test can run against a list of related values with `@pytest.mark.parametrize`. The input and output suites use it for invalid durations, fields and scene-number patterns, reducing repetition without reducing coverage.
- **Assertions.** `assert actual == expected` states a test claim. Assertions should identify the meaningful boundary and object; a passing assertion about an untouched dictionary is not evidence about a processed model.
- **Expected failures and strict xfail.** `@pytest.mark.xfail(strict=True)` records a known defect while making an unexpected pass fail the suite. The invalid UTF-8 marker was removed after the implementation was corrected; leaving it in place would hide a regression in the test itself.
- **Regression tests.** A regression test preserves a check for a defect after it is fixed. The UTF-8 and final scene-number tests remain in the permanent suite so later edits cannot silently reintroduce those failures.
- **Fixtures.** A fixture is repeatable test input, such as [`examples/input_valid.json`](examples/input_valid.json) or a fresh dictionary created by a test. Fixtures make behavior reproducible, but manually prepared fixtures are not evidence of every possible real API response.
- **Dependency injection.** The integration accepts replaceable client and transformer dependencies, allowing mocked success and failure tests without network calls in [`src/integration.py`](src/integration.py). Injection improves testability but does not prove that a real service behaves identically to a mock.

### Configuration and external systems

- **Environment variables.** API keys and model configuration are read from the environment rather than source code in [`src/llm_transform.py`](src/llm_transform.py) and [`src/notion_client.py`](src/notion_client.py). A common mistake is to print the environment while debugging; secrets must remain absent from logs and evidence.
- **API requests and responses.** A request contains method, URL, headers and data; a response contains status, body and sometimes model or token metadata. The client checks status and structure before using a response. Timeouts and unexpected responses remain possible even after a request is sent.
- **Git tracked, untracked and staged files.** Tracked files are already under Git history, untracked files are not yet part of it, and staged files are selected for the next commit. `git diff --check` inspects tracked diffs, so a new untracked file also needs an explicit whitespace check before it is staged.
- **SVG syntax versus visual verification.** XML parsing can prove that tags and attributes are well formed, but it cannot prove that branches, proportions, text placement or symbols communicate correctly. The diagram review therefore checks both syntax and meaning; a renderer was not available for this documentation update.

  ![File existence versus Markdown link syntax](docs/diagrams/15-markdown-link-verification.svg)

  ![Shallow copy versus deep copy](docs/diagrams/16-shallow-vs-deep-copy.svg)

## 14. Documentation as a parallel engineering activity

Documentation is maintained alongside implementation rather than reconstructed only at the end. A discovery can become an observation, a correction can be preserved in verification history, an underlying concept can be explained, and an illustration can make the relationship easier to revisit. This is a methodological decision; its effects on learning outcomes and productivity have not been measured (O71).

The workflow has parallel tracks: application work produces behavior and evidence, while documentation work records meaning, verification and transferable knowledge. The tracks inform one another but do not replace independent verification.

![Parallel development and documentation workflows](docs/diagrams/17-parallel-workflows.svg)

![From discovery to knowledge transfer](docs/diagrams/18-discover-to-transfer.svg)

![Project documentation knowledge base](docs/diagrams/19-documentation-knowledge-base.svg)

![Verification history and refinement cycles](docs/diagrams/20-verification-history.svg)

![Personal learning handbook and research foundation](docs/diagrams/21-learning-handbook.svg)

![Definition of done for substantial milestones](docs/diagrams/22-definition-of-done.svg)

The [illustration index](docs/ILLUSTRATION_INDEX.md) records the purpose and verification status of each diagram. The [verification history](docs/VERIFICATION_HISTORY.md) records reported results and independent findings without inventing timestamps or measurements.

## 15. Practical lessons for future projects

1. Define contracts before asking AI to implement behavior.
2. Keep deterministic responsibilities in code and creative responsibilities in the model.
3. Verify the actual object and boundary under test.
4. Prefer structured error assertions over message matching.
5. Preserve expected-failure tests until the underlying defect is corrected.
6. Measure application stages, but do not confuse them with human production time.
7. Treat external schemas as changeable dependencies.
8. Preserve evidence without exposing secrets or private identifiers.
9. Keep humans responsible for semantic quality and publication.
10. Record limitations and research questions instead of silently expanding scope.

## 16. Glossary of technical concepts

| Term | Meaning in this project |
|---|---|
| Contract | A documented agreement about fields, types, allowed values and behavior between systems. |
| Structural validation | Checking shape, required fields, types and allowed categories. |
| Contextual validation | Checking a result against the original input, such as duration and source quotes. |
| Semantic validation | Judging meaning, factual support and quality; primarily human work here. |
| Strict integer | An integer that does not accept strings, floats or booleans through automatic conversion. |
| Exact substring | A character-for-character sequence occurring in the supplied source content. |
| Idempotency / duplicate prevention | Avoiding creation of a second destination record for the same assignment identifier. |
| Trust boundary | A point where data moves between components with different risks or authority. |
| Fixture | A manually prepared file used for repeatable tests. |
| Mock | A local replacement for an external system used during tests. |
| `xfail` | A test expected to fail because a known defect remains; `strict=True` prevents stale expectations. |
| Non-mutation check | A test checking that an operation does not unexpectedly change the actual object under test. This project uses model snapshots for that purpose. |
| Mutation testing | An established testing technique that deliberately changes production or test logic (a mutation) to check whether the test suite detects it. It is different from this project’s non-mutation checks. |
| Evidence | A saved record of workflow inputs, requests, responses, outputs, metrics and safe summaries. |
| Token usage | Model-reported input, output and total token counts for an API response. |
| `perf_counter()` | A Python high-resolution timer used for elapsed application-stage measurements. |
| Schema compatibility | Agreement between the property names/types expected by code and those exposed by a destination system. |

## Research integrity note

This document reports what the repository, tests and committed evidence establish. It does not claim that supervised incremental development is superior, that the workflow saves money, or that one successful live run represents general reliability.
