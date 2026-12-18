
# AI Content & Storyboard Studio

AI-powered transformation of technical and educational information into structured, audience-specific storyboards for media production.

**Version:** 0.2
**Status:** End-to-end storyboard and multimedia pipeline implemented; CREATIVE-009 completed successfully; remote-CI verification remains
**Project:** Ironhack AI Consulting & Integration – Week 3

## 1. The Problem

Transforming complex technical documentation into accessible educational media content requires time, subject knowledge, creative thinking and production planning.

Content producers and instructional designers must identify relevant information, adapt it to a target audience, develop a narrative and prepare visual concepts.

This project explores how AI can support and partially automate this process while maintaining structured outputs, source traceability and human creative control.

## 2. The Solution

AI Content & Storyboard Studio combines factual source material with a creative brief and transforms them into a structured video storyboard.

Each storyboard contains:

- Title and learning objective.
- Individual scenes and durations.
- Shot types and visual direction.
- Narration.
- On-screen text.
- Source references.
- Warnings, where applicable.

Day 2 established input validation and the Notion client. Day 3 added the reusable system prompt, Pydantic output/contextual validation, the OpenAI transformation, end-to-end orchestration and automatic evidence collection. The integration records an application-level LLM request representation, explicit request states and execution metrics, displays source quotes in Notion, preserves the original learning objective in Python and distinguishes confirmed delivery from evidence-writing failure. Generated storyboards remain drafts requiring human review.

## 3. Initial Use Case

The initial case study uses the Sony Alpha 7R III instruction manual as source material for educational camera tutorials.

Example tutorial topics:

- Taking your first photograph.
- Attaching a lens.
- Understanding autofocus.
- Recording video.
- Using camera controls.

The application is designed around a reusable data structure rather than camera-specific application logic.

## 4. System Architecture

```mermaid
flowchart TD
    A[Source Material + Creative Brief] --> B[Local JSON]
    B --> C[Strict Input Validation]
    C --> D{Early project_id duplicate?}
    D -->|Yes: stop| X[Safe error + failure evidence]
    D -->|No| E[Prepare minimal LLM request]
    E --> F[OpenAI structured transformation]
    F --> G[Structural + contextual validation]
    G -->|Invalid or insufficient: stop| X
    G --> H[Python builds final draft record]
    H --> I[Final validation + duplicate check]
    I --> J[Notion delivery]
    J --> K{Confirmed page?}
    K -->|No| X
    K -->|Yes| L[Draft record + human review]

    subgraph Evidence[Cross-cutting application evidence]
        EV[Stage files, metrics, request states, sanitized errors]
    end
    B -.-> EV
    C -.-> EV
    D -.-> EV
    E -.-> EV
    F -.-> EV
    G -.-> EV
    H -.-> EV
    J -.-> EV

    S[Standalone Notion schema check] -. read-only preflight .-> T[Expected 13-property schema]
    Q[Tests + pre-commit + Gitleaks + GitHub Actions] -. development/security controls .-> C
```

The complete workflow is implemented: input validation, early duplicate checking, one structured OpenAI transformation, structural and contextual validation, Python-owned final output construction, final duplicate checking, Notion delivery confirmation and per-run evidence collection. Safe error formatting applies at application boundaries. The standalone schema check and development/security controls are outside the paid normal workflow.

The opt-in unified multimedia pipeline extends this workflow without changing the storyboard contracts. It can derive a project visual identity, build deterministic scene prompts, generate and validate one image per scene, generate and validate one narration clip per non-empty scene, and export a self-contained interactive HTML storyboard. It passes actual returned artifact paths between stages, records stage evidence, stops on failure and preserves human review as a required checkpoint.

CREATIVE-009 completed this pipeline in one bounded live execution in 62.725 seconds. It used the `beginner_60s` production profile and targeted narration correction strategy, accepted the initial six-scene storyboard without correction, generated six images and six audio clips, delivered the storyboard to Notion and produced a production-ready multimedia HTML draft. This is an engineering demonstration, not a claim of factual, creative, technical or business-quality sufficiency.

For detailed architecture, trust boundaries and validation rules, see `DESIGN.md` and `contracts.md`.

## 5. Technology Stack

| Technology | Purpose |
|---|---|
| Python | Application logic and integration |
| JSON | Structured data exchange |
| Pydantic | Strict input and contextual output validation |
| OpenAI API | Configurable structured storyboard generation |
| Notion API | Destination system |
| Pillow | Image decoding, normalization and validation |
| ffmpeg / ffprobe | Audio decoding and measured duration validation |
| Pytest | Automated testing |
| Git and GitHub | Version control |
| VS Code and Codex | Development environment |

## 6. Project Objectives

- Connect two independent systems.
- Define and enforce system contracts.
- Integrate an LLM into a controlled workflow.
- Separate deterministic application logic from creative AI tasks.
- Validate input and output.
- Handle failures and prevent duplicate records.
- Maintain source traceability.
- Explore the practical value of AI-assisted content production.

## 7. Repository Structure

```text
ai-content-storyboard-studio/
├── README.md
├── AGENTS.md
├── contracts.md
├── DESIGN.md
├── FUTURE_DEVELOPMENT.md
├── OBSERVATIONS.md
├── RESEARCH_FINDINGS.md
├── requirements.txt
├── .env.example
├── .gitignore
├── .pre-commit-config.yaml
├── .github/workflows/ci.yml
├── prompts/storyboard_system_prompt.txt
├── src/
│   ├── input_validation.py
│   ├── output_validation.py
│   ├── llm_transform.py
│   ├── notion_client.py
│   ├── integration.py
│   ├── evidence.py
│   └── error_formatting.py
├── examples/             # JSON fixtures
├── scripts/              # simulated failure evidence generator
├── tests/
├── evidence/             # live and simulated run evidence
├── media_production/     # project-specific images, audio and HTML outputs
└── docs/
    ├── ILLUSTRATION_INDEX.md
    ├── EVIDENCE_INDEX.md
    ├── VERIFICATION_HISTORY.md
    └── diagrams/
```

The repository contains the Day 2 source loader and Notion client, plus the Day 3 prompt, OpenAI transformer, output validator, end-to-end integration and automatic evidence collection.

## 8. Documentation

| File | Description |
|---|---|
| AGENTS.md | Instructions for the AI coding assistant |
| contracts.md | Input, LLM and output contracts |
| DESIGN.md | Architecture, trust boundaries and success criteria |
| FUTURE_DEVELOPMENT.md | Future features and research questions |
| RESEARCH_FINDINGS.md | Thematic learning, engineering findings and research notes |
| [docs/ILLUSTRATION_INDEX.md](docs/ILLUSTRATION_INDEX.md) | Educational diagram catalogue and verification status |
| [docs/VERIFICATION_HISTORY.md](docs/VERIFICATION_HISTORY.md) | Reported and independently verified review cycles |
| src/ | Python application code |
| examples/ | Example inputs and outputs |
| tests/ | Automated tests |
| evidence/ | Evidence of successful and failed runs |
| [docs/EVIDENCE_INDEX.md](docs/EVIDENCE_INDEX.md) | Required failure-scenario evidence map |
| `.github/workflows/ci.yml` | Test and full-history secret-scanning CI |
| `.pre-commit-config.yaml` | Local staged-change Gitleaks protection |

The four JSON files in `examples/` are manually prepared test fixtures:

| File | Purpose | Status |
|---|---|---|
| `input_valid.json` | Valid source material and creative brief | Test fixture |
| `input_invalid.json` | Missing fields and invalid duration type | Rejection test fixture |
| `llm_response.json` | Contract-shaped storyboard response | Manually prepared fixture, not an actual LLM response |
| `output_record.json` | Contract-shaped final output record | Manually prepared fixture, not an actual generated delivery |

Day 2 evidence includes:

- `evidence/day2_notion_connection.txt` — successful connection test.
- `evidence/day2_duplicate_rejection.txt` — duplicate assignment rejection.
- `evidence/day2_notion_storyboard.webp` and `evidence/day2_notion_response.json` remain local/private destination evidence and are excluded from publication.
- `evidence/day3_llm_response.json` — successful live OpenAI response preserved for evidence.
- Historical live-run directories under `evidence/runs/` remain local/private. Only the CREATIVE-006 and CREATIVE-008 output-record fixtures required by offline media tests are publication candidates.
- `docs/EVIDENCE_INDEX.md` — map of all six required failure scenarios to live, simulated and automated evidence.
- `evidence/simulated_runs/` — controlled local demonstrations for missing input, invalid input type, invalid LLM JSON, missing LLM output fields and Notion delivery failure. These are simulated, not live service responses.
- `evidence/day3_notion_database.webp` — Notion database view after live testing.
- `evidence/day3_notion_generated_storyboard.webp` — Generated storyboard view in Notion.

## 9. Installation and Setup

Setup with Python 3.11.7:

```bash
python3.11 --version  # should report Python 3.11.7
python3.11 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
```

The audio validation and generation phase also requires the system tools
`ffmpeg` and `ffprobe`. On Ubuntu-based CI they are installed before tests;
install equivalent tools locally when running the audio tests or live audio
generation.

Required only for live OpenAI and Notion commands:

- OPENAI_API_KEY
- NOTION_API_KEY
- NOTION_DATA_SOURCE_ID
- OPENAI_MODEL

API credentials must never be committed to the repository.

For live execution, create a private `.env` from the template and fill in the
values locally. Do not display, paste or commit the values, and do not include
them in evidence:

```bash
cp .env.example .env
# Edit .env locally with your own values; never display or commit it.
```

Tests, dry-run mode, schema tests and simulated failure demonstrations use synthetic configuration or mocked boundaries and do not require `.env`, credentials or network access.

Optional development and security tooling:

- Gitleaks 8.30.1 for local secret scanning.
- Pre-commit for staged-change protection.
- GitHub Actions for remote test and history-scanning CI.

## 10. Running Local Tests and Application Commands

Run the complete offline regression suite:

```bash
python -m pytest -q
```

The current regression result is 524 passing tests. This command is offline
and does not require credentials or external services.

Validate the valid input fixture:

```bash
python -m src.input_validation examples/input_valid.json
```

Validate the invalid input fixture and confirm that it is rejected:

```bash
python -m src.input_validation examples/input_invalid.json
```

Test the Notion connection manually (live Notion request; requires `.env`):

```bash
python -m src.notion_client --connection-test
```

Run the standalone read-only Notion schema check (live Notion request; no write). It returns exit code 0 when the expected properties and required options are compatible, and exit code 1 otherwise:

```bash
python -m src.notion_client --schema-check
```

Deliver the storyboard fixture to Notion (live request; creates a Notion page if the project ID is unused):

```bash
python -m src.notion_client --deliver examples/output_record.json
```

The Day 2 Notion connection succeeded with HTTP status 200, and the storyboard fixture was delivered successfully. The Notion client uses API version `2025-09-03`.

Prepare the OpenAI request without accessing credentials or making an API call:

```bash
python -m src.llm_transform examples/input_valid.json --dry-run
```

Run the live OpenAI transformation after configuring `OPENAI_API_KEY` and `OPENAI_MODEL` (paid external request):

```bash
python -m src.llm_transform examples/input_valid.json
```

The first live API connection using `gpt-4.1-mini` succeeded, but the response was correctly rejected because scene 4 contained a non-matching source quote. After the diagnostic message was improved, a second request using the same model, prompt and input passed contextual validation. The successful response is preserved in `evidence/day3_llm_response.json`.

Validate a saved LLM response and construct the final draft output record independently:

```bash
python -m src.output_validation evidence/day3_llm_response.json examples/input_valid.json
```

Run the complete workflow (live OpenAI request and, if valid, Notion page creation):

```bash
python -m src.integration examples/input_valid.json
```

Production validation and bounded correction are opt-in. Select the initial
beginner tutorial profile explicitly:

```bash
.venv/bin/python -m src.integration examples/input_valid.json --production-profile beginner_60s
```

The default correction strategy is `full_storyboard`. The optional targeted
narration strategy can be selected only with an active production profile:

```bash
.venv/bin/python -m src.integration examples/input_valid.json \
  --production-profile beginner_60s \
  --correction-strategy targeted_narration
```

Targeted correction requests replacement narration only for deterministically
selected scenes. Python merges and fully revalidates the independent copy;
scene-count, duration, structural and source-quote violations stop safely
without automatic fallback to full-storyboard correction.

Without `--production-profile`, the existing workflow remains unchanged. The
selected profile must be compatible with the creative brief duration. Invalid
profile names and incompatible durations stop before Notion initialization or
an LLM call. Dry-run selection is also local and credential-free:

```bash
.venv/bin/python -m src.integration examples/input_valid.json \
  --production-profile beginner_60s --dry-run
```

When production validation fails, the controller sends structured blocking
feedback to a bounded revision function, re-runs structural and production
validation, and allows at most two corrections for `beginner_60s`. Warnings do
not trigger correction. Structural failures, revision exceptions and exhausted
attempts stop safely without creating a Notion page. Narration is never
silently truncated or manually rewritten.

Production-enabled evidence is stored in the unique local run directory under
`evidence/runs/`. Historical live-run evidence and Notion responses are kept
private for publication; the public snapshot retains only the minimal output
record fixtures required for offline media tests:

- `07_production_profile.json` — selected profile and configuration result.
- `08_production_attempts.json` — complete attempt history, validation results,
  corrective feedback and exact application-level revision requests.
- `08_correction_llm_request_N.json` and
  `09_correction_llm_response_N.json` — credential-free live correction request
  and response evidence when available.

Failed correction runs retain their evidence and summary but do not create a
final output record or Notion page. Existing evidence-writing is atomic and
exclusive; credentials, authorization headers and sensitive SDK configuration
are excluded.

The public demonstration files are the CREATIVE-006 graphite image preview,
the complete self-contained CREATIVE-008 multimedia HTML, and the complete
self-contained CREATIVE-009 multimedia HTML. Generated media are conceptual
portfolio demonstrations and may require separate distribution-rights review;
they do not establish technical accuracy or ownership of any underlying
product imagery.

Generate reproducible simulated failure evidence without credentials or external APIs:

```bash
python scripts/generate_failure_evidence.py
```

The live Day 3 tests were:

| Test | Result |
|---|---|
| A — invalid input | Exit 1; three validation errors; no external API calls; one evidence file. Measured application time: 0.002 seconds. |
| B — duplicate `PROJECT-001` | Exit 1; OpenAI not attempted; no page created; two evidence files. Early duplicate check: 0.456 seconds; total application time: 0.458 seconds. |
| C — successful `PROJECT-003` | Exit 0; four scenes of 10, 15, 15 and 20 seconds; all quotes matched; six evidence files. |

Test C used requested model `gpt-4.1-mini` and returned model `gpt-4.1-mini-2025-04-14`. It used 953 input tokens, 551 output tokens and 1,504 total tokens. OpenAI took 7.217 seconds, the early Notion duplicate check took 0.353 seconds, Notion delivery took 0.692 seconds and total measured application execution took 8.341 seconds.

These measurements exclude manual source and brief preparation, human review, corrections and other production work. They do not establish productivity improvements, monetary savings or statistical reliability.

`PROJECT-001` and `PROJECT-003` have already been delivered in the current demonstration Notion database. A new successful live delivery therefore requires a previously unused `project_id`; duplicate rejection for those existing IDs is expected behavior, not an application failure.

To prepare a new demonstration input without changing the committed fixture or overwriting prior evidence, copy `examples/input_valid.json` to a separate local file, change only its `project_id` to an unused value, and run the integration with that file:

```bash
cp examples/input_valid.json /tmp/input_project_new.json
# Edit /tmp/input_project_new.json and set a previously unused project_id.
python -m src.integration /tmp/input_project_new.json
```

The integration creates a new unique evidence directory for the run.

### Unified multimedia pipeline

The unified pipeline is dry-run by default. It coordinates storyboard
generation and optional production validation, automatic visual identity and
prompt generation, image generation, audio generation and self-contained HTML
export. The `beginner_60s` profile remains explicitly selectable and is not
imposed on other storyboard formats.

CREATIVE-009 dry-run:

```bash
.venv/bin/python -m src.pipeline \
  experiments/creative_storyboards/09_cinematic_tutorial.json \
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

Live execution requires the explicit `--live` flag:

```bash
.venv/bin/python -m src.pipeline \
  experiments/creative_storyboards/09_cinematic_tutorial.json \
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

The current safeguards plan one initial storyboard request, at most two
storyboard corrections, one visual-identity request, six image requests and
six audio requests. Image and audio preflight figures are application-side
estimates (`$0.60` and `$0.30` respectively for six requests); they are not
provider billing caps. Actual usage or cost may be unavailable. There are no
automatic retries, silent overwrites or automatic narration rewrites.

Project-specific artifacts are stored under `media_production/PROJECT-ID/`,
including `visual_identity.json`, `image_prompts.json`, `manifest.json`,
`audio_manifest.json`, `exports/storyboard_multimedia.html` and stage
evidence. JSON remains the source of truth and Notion remains the collaboration
and review destination. Generated media and the HTML output require human
editorial, factual and technical review.

### Optional local security checks

Install Gitleaks 8.30.1 separately and scan available Git history with redacted output:

```bash
gitleaks git --log-opts="--all" --redact=100 .
```

Install and run the local staged-change hook:

```bash
pre-commit install
pre-commit run
```

`pre-commit run` checks staged changes, which is the scope of the configured
commit hook. Use `pre-commit run --all-files` only when deliberately scanning
the entire working tree.

The repository also contains `.github/workflows/ci.yml`, which runs tests and a full-history Gitleaks scan on pushes and pull requests. Remote CI execution has not yet been verified.

## 11. Project Scope

Completed functionality covers:

Local JSON → Strict Pydantic Input Validation → Early Duplicate Check → OpenAI Transformation → Structural, contextual and production validation → Bounded correction → Draft Output Record → Final Duplicate Check → Confirmed Notion Delivery → Visual identity → Images → Audio → Self-contained HTML → Sanitized Evidence

The Notion client uses `project_id` as the unique assignment identifier and stores processed project IDs in Notion itself. The same `source_id` can be reused for different projects. Duplicate checking works for sequential executions, but it does not guarantee protection against concurrent requests.

Automated source extraction, additional content formats, graphical interfaces,
automatic video generation and additional destination systems remain outside
the current scope. Image, audio and HTML generation are implemented as a
standalone multimedia production extension; PDF remains optional future work.

## 12. Limitations and Human Review

AI-generated storyboards may contain factual inaccuracies, unsuitable creative suggestions or unrealistic production timings.

Structural validation does not guarantee factual accuracy, educational quality or production feasibility.

Exact source-quote matching improves traceability but does not prove that every generated factual claim is supported by the source. Human factual and educational review remains necessary. Two live requests are insufficient to establish a meaningful model failure rate.

All generated storyboards remain drafts requiring human review.

Measured application execution time is not total human production time. The efficiency and commercial value of the automated workflow have not yet been established.

## 13. Source Material

Sony Alpha 7R III (ILCE-7RM3) Instruction Manual.

Official document:
https://www.sony.com/electronics/support/res/manuals/4728/f51f7b80de21001b082bce1e3aa94384/47287794M.pdf

The manual is used as reference material for educational test assignments. Sony retains its respective intellectual property rights.

This is an independent educational project and is not affiliated with Sony.

## 14. Remaining Verification and Publication Tasks

- Clean-environment installation and offline reproduction are complete and independently verified.
- Execute the configured GitHub Actions workflow remotely.
- Temporary notebook exports and earlier simulated-evidence attempts have been archived outside the repository; the final simulated evidence batch is retained in the repository.
- Remote CI execution remains pending.
- Complete the final review and prepare the Day 5 presentation and submission.

## 15. Future Development

Potential extensions include more complex source documents, adaptive scene
counts and durations, multiple shots per scene, semantic redundancy detection,
technical image accuracy and visual continuity, configurable audio identity,
synchronized storyboard playback, professional cinematography metadata, more
flexible print and export layouts, model migration and provider abstraction,
and measurement of business value against manual production workflows.

See `FUTURE_DEVELOPMENT.md` for the complete backlog.

## 16. About

Developed by Benji Müller as part of the Ironhack AI Consulting & Integration Bootcamp, December 2026.

The project explores the intersection of artificial intelligence, media production, instructional design and workflow automation.

## Explore the Project

### Interactive Learning Notebook — V4.0

A visual and interactive learning handbook documenting the project's development, technical architecture, experiments, engineering decisions, failures, corrections and lessons learned.

[Open the Learning Notebook website](https://benji-mueller.github.io/ai-content-storyboard-studio-v2/learning-notebook/) · [View source files](docs/learning-notebook/)

### Project Presentation

The final Ironhack Project 1 presentation introduces the real-world problem, the V2 solution, the multimedia production pipeline, validation safeguards and experimental results.

[Download the presentation (PowerPoint)](docs/presentation/Storyboard_Studio_Presentation.pptx)