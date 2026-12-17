# Engineering and Research Observations

**Project:** AI Content & Storyboard Studio
**Purpose:** Preserve technical findings, experimental results, design decisions, limitations and open research questions.
**Scope:** Version 1 observations are evidence-based and do not automatically expand implementation scope.

## O01 — Pydantic validates structure, not factual accuracy

- **Date / project day:** Day 2–3
- **Category:** Validation limitation
- **Status:** observed
- **Observation:** Pydantic validates fields, types, allowed values and structural rules. It does not determine whether a generated claim is factually correct.
- **Impact:** A response can pass schema and contextual validation while still requiring factual review.
- **Current V1 decision:** Use Pydantic at system boundaries and retain human factual review.
- **Future improvement:** Related to F18 and F22.

## O02 — Python should preserve original metadata

- **Date / project day:** Day 2–3
- **Category:** Architecture decision
- **Status:** design decision
- **Observation:** Identifiers and source metadata are controlled by Python rather than being reproduced by the LLM.
- **Impact:** The final record remains traceable and avoids metadata transcription errors.
- **Current V1 decision:** Python combines the validated LLM response with the original input and preserves the original metadata.
- **Future improvement:** None required for V1.

## O03 — AI-assisted learning objective refinement may be useful

- **Date / project day:** Day 3
- **Category:** Research question
- **Status:** open question
- **Observation:** AI may help develop or refine learning objectives, but the current workflow must preserve the approved objective.
- **Impact:** Refinement could improve briefs, but it could also change the owner’s intended outcome.
- **Current V1 decision:** Preserve the original learning objective unchanged in the final output.
- **Future improvement:** F20.

## O04 — Exact quotes do not prove complete claim support

- **Date / project day:** Day 3
- **Category:** Traceability limitation
- **Status:** potential limitation
- **Observation:** An exact source quote can be present while other claims in the same scene remain unsupported or overextended.
- **Impact:** Quote matching improves traceability but cannot replace factual review.
- **Current V1 decision:** Require exact substring matching for non-null quotes and keep human factual review.
- **Future improvement:** F21 and F22.

## O05 — Quotes refer to normalized input text

- **Date / project day:** Day 3
- **Category:** Source limitation
- **Status:** observed
- **Observation:** The current `source_content` is a paraphrased extract from the Sony manual, not necessarily a verbatim PDF passage.
- **Impact:** A valid quote proves a match to the normalized input, not necessarily to the original PDF wording.
- **Current V1 decision:** Match quotes against the supplied `source_content` and label its provenance clearly.
- **Future improvement:** F01 and F21.

## O06 — Identical requests can produce different LLM results

- **Date / project day:** Day 3
- **Category:** Live experiment
- **Status:** observed
- **Observation:** The first live request using the same model, prompt and input failed source-quote validation for scene 4. The second request passed validation.
- **Impact:** One successful request does not establish deterministic behavior or a meaningful failure rate.
- **Current V1 decision:** Validate every response and reject invalid output without automatic repair.
- **Future improvement:** F24.

## O07 — Technical validity does not ensure content quality

- **Date / project day:** Day 3
- **Category:** Quality limitation
- **Status:** potential limitation
- **Observation:** A storyboard can satisfy the contract while containing questionable educational, factual or visual decisions.
- **Impact:** Contract compliance is necessary but not sufficient for production readiness.
- **Current V1 decision:** Keep quality assessment with a human reviewer.
- **Future improvement:** F22.

## O08 — Human review remains necessary

- **Date / project day:** Day 2–3
- **Category:** Governance decision
- **Status:** design decision
- **Observation:** Human judgement is required for factual accuracy, educational quality, creative quality and publication approval.
- **Impact:** The workflow produces drafts, not autonomous publication-ready content.
- **Current V1 decision:** All successful storyboards remain `draft` records and include human-review guidance.
- **Future improvement:** F10 and F22.

## O09 — Early duplicate detection avoids unnecessary paid requests

- **Date / project day:** Day 3
- **Category:** Workflow design
- **Status:** design decision
- **Observation:** Checking `project_id` before the LLM request prevents a known duplicate from causing an unnecessary OpenAI request.
- **Impact:** This can reduce avoidable latency and API cost.
- **Current V1 decision:** Perform the early check after input validation and before the LLM call.
- **Future improvement:** None required for the current design.

## O10 — Notion can persist processed project IDs

- **Date / project day:** Day 2–3
- **Category:** Architecture decision
- **Status:** observed
- **Observation:** The Notion data source stores successfully processed `project_id` values and is queried for duplicate detection.
- **Impact:** A separate duplicate-tracking database is not required for V1.
- **Current V1 decision:** Use Notion as the persistent store and retain a second check before page creation.
- **Future improvement:** Consider a stronger concurrency control strategy if the system expands.

## O11 — Two duplicate checks do not prevent concurrent races

- **Date / project day:** Day 2–3
- **Category:** Concurrency limitation
- **Status:** potential limitation
- **Observation:** Two concurrent submissions can both pass the query before either creates its page.
- **Impact:** Sequential duplicate prevention is supported, but concurrent protection is not guaranteed.
- **Current V1 decision:** Document the limitation and keep the workflow single-assignment and simple.
- **Future improvement:** A transactional or externally coordinated uniqueness mechanism may be needed beyond V1.

## O12 — Destination creation may be uncertain after a successful request

- **Date / project day:** Day 3
- **Category:** Delivery limitation
- **Status:** potential limitation
- **Observation:** Notion may create a page even if the application receives an unexpected response or experiences a timeout. This has not been reproduced as a live failure.
- **Impact:** Blind retries could create duplicate records.
- **Current V1 decision:** Do not automatically retry page creation; distinguish attempted delivery from confirmed delivery in evidence.
- **Future improvement:** Improve reconciliation of uncertain delivery outcomes.

## O13 — Automatic retries can create duplicates and costs

- **Date / project day:** Day 2–3
- **Category:** Reliability decision
- **Status:** design decision
- **Observation:** Retrying an uncertain page creation or failed LLM request can create duplicate records or unnecessary API costs.
- **Impact:** Reliability strategies must account for side effects, not only transport errors.
- **Current V1 decision:** No automatic retries are used for OpenAI or Notion requests.
- **Future improvement:** Any retry policy should be evaluated as part of F24.

## O14 — Rejected LLM responses should be preserved

- **Date / project day:** Day 3
- **Category:** Evidence limitation
- **Status:** observed
- **Observation:** The first rejected live response was not saved. The later evidence design captures response content when the SDK makes it available.
- **Impact:** Missing rejected output makes debugging and failure analysis harder.
- **Current V1 decision:** Preserve available rejected response content and record when content is unavailable; do not make additional requests.
- **Future improvement:** Comprehensive failure testing and automatic evidence collection remain implementation priorities.

## O15 — Public evidence requires sanitization

- **Date / project day:** Day 2–3
- **Category:** Security practice
- **Status:** observed
- **Observation:** API evidence can contain private Notion identifiers and URLs even when it contains no API key.
- **Impact:** Evidence intended for GitHub must be sanitized without losing useful storyboard properties.
- **Current V1 decision:** Keep original private evidence restricted and publish only anonymized copies.
- **Future improvement:** Automatic evidence collection should retain this sanitization boundary.

## O16 — Workflow efficiency has not been demonstrated

- **Date / project day:** Day 3
- **Category:** Research limitation
- **Status:** open question
- **Observation:** The project has not measured whether the structured workflow is faster or more efficient than manual production or direct ChatGPT prompting.
- **Impact:** No efficiency or commercial-value claim is currently justified.
- **Current V1 decision:** Treat efficiency as an unverified research question.
- **Future improvement:** F15.

## O17 — LLMs may differ in quality, reliability and cost

- **Date / project day:** Day 3
- **Category:** Research question
- **Status:** open question
- **Observation:** Different models may produce different results in quality, speed, contract compliance, failure rate and cost.
- **Impact:** The current two-request observation cannot support model selection claims.
- **Current V1 decision:** Keep the model configurable and make no comparative claim.
- **Future improvement:** F24.

## O18 — Correct durations can still hide unrealistic narration

- **Date / project day:** Day 3
- **Category:** Quality limitation
- **Status:** potential limitation
- **Observation:** Scene durations can sum exactly to the requested total while narration or actions remain unrealistic for the available time.
- **Impact:** Arithmetic validation does not establish production feasibility.
- **Current V1 decision:** Validate duration totals and leave narration feasibility to human review.
- **Future improvement:** F22.

## O19 — Shared models avoid conflicting validation rules

- **Date / project day:** Day 2–3
- **Category:** Architecture lesson
- **Status:** observed
- **Observation:** Reusing `InputData`, `StoryboardResponse` and `FinalOutputRecord` keeps validation rules consistent across modules.
- **Impact:** A competing schema could accept or reject different data at different workflow stages.
- **Current V1 decision:** Reuse the existing Pydantic models in transformation, output validation and Notion delivery.
- **Future improvement:** None required for V1.

## O20 — Injectable dependencies enable low-cost testing

- **Date / project day:** Day 3
- **Category:** Testing design
- **Status:** observed
- **Observation:** Injectable input loaders, storyboard generators, Notion factories and progress reporters allow mocked workflow tests without real API requests or additional costs.
- **Impact:** Success and failure paths can be exercised locally while protecting credentials and external systems.
- **Current V1 decision:** Preserve injectable dependencies in the orchestration layer.
- **Future improvement:** Expand comprehensive failure coverage.

## O21 — Dependency environments can be incompatible

- **Date / project day:** Day 3
- **Category:** Reproducibility limitation
- **Status:** observed
- **Observation:** Codex encountered Pydantic 1.x in system Python while the project virtual environment uses Pydantic 2.x. Compilation alone did not establish runtime compatibility.
- **Impact:** Commands run outside `.venv` can fail even when the project environment works.
- **Current V1 decision:** Use the project virtual environment for runtime checks and document setup requirements.
- **Future improvement:** Add reproducible environment verification to project testing.

## O22 — Attempted delivery must be distinguished from confirmed delivery

- **Date / project day:** Day 3
- **Category:** Evidence design
- **Status:** design decision
- **Observation:** The workflow now validates the returned Notion page object and non-empty page ID immediately after the client call, before marking delivery as confirmed or treating later evidence writing as complete. Unexpected responses are preserved when the evidence write is possible.
- **Impact:** Run summaries can distinguish confirmed page creation from incomplete evidence collection or an unexpected destination response.
- **Current V1 decision:** Mark delivery as confirmed only after response validation; then save the sanitized response and report evidence failures separately without retrying delivery.
- **Future improvement:** Related to uncertain-delivery reconciliation described in O12.

## O23 — Evidence is organized per run and must not overwrite prior runs

- **Date / project day:** Day 3
- **Category:** Evidence design
- **Status:** design decision
- **Observation:** Run evidence is placed in a unique folder using a safe project identifier plus a UTC timestamp and unique suffix.
- **Impact:** Successful and failed runs can be compared without losing previous evidence.
- **Current V1 decision:** Use exclusive file creation and never retry delivery merely because evidence writing fails.
- **Future improvement:** Automatic evidence collection is now implemented locally; broader failure coverage remains a testing task.

## O24 — The LLM request boundary intentionally excludes internal identifiers

- **Date / project day:** Day 3
- **Category:** Trust boundary
- **Status:** design decision
- **Observation:** The request sends transformation fields only and keeps project IDs, source IDs, references, pages and credentials under Python control.
- **Impact:** This reduces unnecessary disclosure and prevents the LLM from becoming the authority for assignment identity or destination metadata.
- **Current V1 decision:** Preserve the minimal contract-approved request and validate all returned content before delivery.
- **Future improvement:** F17 and F18 may define reusable variations without weakening this boundary.

## O25 — Evidence writing may fail after a successful external operation

- **Date / project day:** Day 3
- **Category:** Code-review finding
- **Status:** potential limitation
- **Observation:** Notion page creation and local evidence writing are separate operations. Evidence writing can fail after Notion has confirmed page creation.
- **Impact:** The workflow can have a created page but incomplete local evidence.
- **Current V1 decision:** Report confirmed page creation separately from evidence-collection failure, return a non-zero exit code and never retry delivery automatically.
- **Future improvement:** Improve evidence durability and reconciliation without repeating destination writes.

## O26 — Structured-output SDKs may limit rejected raw-response access

- **Date / project day:** Day 3
- **Category:** Code-review finding
- **Status:** potential limitation
- **Observation:** A structured-output SDK may raise a parsing or API exception before exposing the raw model content to the application.
- **Impact:** Some rejected responses cannot be preserved; fabricating their content would make evidence misleading.
- **Current V1 decision:** Preserve model content before contextual validation when available, otherwise record whether the request was prepared and that response content was unavailable.
- **Future improvement:** Reassess SDK response access without adding additional requests or weakening validation.

## O27 — Application request evidence may differ from SDK HTTP payload

- **Date / project day:** Day 3
- **Category:** Code-review finding
- **Status:** potential limitation
- **Observation:** The saved request contains the application-level model, messages and schema representation. SDK processing may change the final serialized HTTP payload.
- **Impact:** Request evidence supports workflow inspection but is not a wire-level request capture.
- **Current V1 decision:** Label the evidence explicitly and avoid HTTP interception or extra dependencies.
- **Future improvement:** Add a carefully scoped transport-level diagnostic only if future research justifies it.

## O28 — Broad sanitization can remove useful public references

- **Date / project day:** Day 3
- **Category:** Code-review finding
- **Status:** potential limitation
- **Observation:** Redacting every URL or UUID from destination evidence could remove legitimate public source references.
- **Impact:** Over-sanitized evidence loses traceability and research value.
- **Current V1 decision:** Preserve ordinary public source references while redacting Notion URLs and identifiers in the saved destination response.
- **Future improvement:** Review sanitization rules when additional destination response shapes are supported.

## O29 — Error messages may contain sensitive information

- **Date / project day:** Day 3
- **Category:** Code-review finding
- **Status:** potential limitation
- **Observation:** Exception text can contain credentials, private identifiers, URLs or local filesystem paths even when normal application messages do not.
- **Impact:** Copying raw errors into public evidence can expose information unrelated to the workflow result.
- **Current V1 decision:** Sanitize error details before writing run summaries while retaining a useful safe description.
- **Future improvement:** Add broader failure-path tests for error sanitization. Pattern-based sanitization reduces exposure risk but cannot guarantee removal of every possible secret format.

## O30 — Incremental AI-assisted development supports understanding

- **Date / project day:** Week 3 development
- **Category:** Development methodology
- **Status:** design decision
- **Observation:** The project was built incrementally: individual contracts, modules and integrations were implemented, reviewed and independently tested before being connected. Codex was not asked to generate the entire application in one prompt.
- **Impact:** Component-level work may make debugging, reliability review, maintenance and human understanding more manageable. This is a reasoned potential benefit, not a measured comparison.
- **Current V1 decision:** Continue with small, reviewable changes and explicit verification at system boundaries.
- **Future improvement:** A comparative development-process study would be needed before claiming that incremental AI-assisted development is empirically superior.

## O31 — AI implementation reports require independent verification

- **Date / project day:** Week 3 development
- **Category:** Development methodology
- **Status:** observed
- **Observation:** The observation notebook was reported as complete with 24 entries, but two subsequently discussed limitations still required explicit inclusion. Evolving instructions and context across conversations may contribute to discrepancies of this kind; the event should not be attributed entirely to a coding-agent failure.
- **Impact:** Completion reports can be incomplete even when the underlying work is substantially present, so important requirements need direct inspection and targeted checks.
- **Current V1 decision:** Verify reported file contents, identifiers and requested requirements independently before accepting a task as complete.
- **Future improvement:** Use lightweight document checklists or automated consistency checks where they provide value, without expanding the current V1 scope.

## O32 — Verification effort should be proportional to risk

- **Date / project day:** Week 3 development
- **Category:** Development methodology
- **Status:** design decision
- **Observation:** Rigorous human supervision improves confidence but consumes time; AI assistance improves productivity but does not remove the need for judgement. Critical application logic, external APIs, validation and security therefore require stronger verification than minor documentation or formatting changes.
- **Impact:** Risk-based verification balances reliability with the productivity benefits of AI-assisted development.
- **Current V1 decision:** Apply the strongest review and mocked testing to workflow control, validation, evidence sanitization and external-system boundaries; use lighter checks for low-risk documentation edits.
- **Future improvement:** Refine risk-based review checklists as the project and evidence base grow.

## O33 — AI-assisted development productivity requires comparative study

- **Date / project day:** Week 3 development
- **Category:** Development methodology research
- **Status:** open question
- **Observation:** The relevant research question is which combination of AI autonomy, human supervision, incremental development and automated verification produces the best overall development outcomes. Candidate approaches are single-prompt application generation, autonomous coding-agent development, incremental human-supervised development as used here, and hybrid development with risk-based supervision.
- **Impact:** The approaches may differ in total development time, active human working time and cognitive effort, AI token consumption and cost, debugging and rework, requirements compliance, reliability, security, maintainability, human understanding and long-term extensibility.
- **Current V1 decision:** Use incremental, human-supervised development with targeted verification as a deliberate methodological choice. It is not treated as empirically superior.
- **Future improvement:** Conduct the comparative study described in F25, informed by O16, O17, O20, O30, O31 and O32. This is future research and does not expand the current V1 implementation scope.

## O34 — Structured storyboards could support generative media production

- **Date / project day:** Week 3 development
- **Category:** Future architecture research
- **Status:** open question
- **Observation:** Validated storyboard scenes could become structured inputs for model-specific image and video generation prompts. Relevant scene data includes visual direction, shot type, duration and narration. Adobe Firefly, Higgsfield, Runway, Sora, Veo and Kling are exploratory examples, not verified integrations.
- **Impact:** A future media layer could support text-to-image, text-to-video and image-to-video workflows, including camera movement, framing, lighting, visual style and consistency of characters, products and scenes. It would also introduce questions about factual accuracy in technical demonstrations, production time, generation costs and quality across traditional, AI-generated and hybrid workflows.
- **Current V1 decision:** Do not generate media or connect to these platforms. Require human approval before any future media generation or publication, and distinguish prompt generation from actual image or video generation.
- **Future improvement:** F26, with related possibilities in F08 and F09. These are exploratory directions and do not expand the current V1 implementation scope.

## O35 — Execution metrics improve evidence but remain incomplete

- **Date / project day:** Day 3
- **Category:** Measurement design
- **Status:** design decision
- **Observation:** Model identity, token usage, OpenAI call duration, Notion timing and total workflow duration make runs easier to compare and diagnose. Measurements can be unavailable when a stage is never reached or the SDK does not return usage data.
- **Impact:** Metrics support the comparative questions in F15, F24 and F25, but they do not by themselves measure quality, reliability, cognitive effort or production value. Timing is local application-execution timing and may vary with environment and network conditions. It excludes manual source preparation, creative brief preparation, human review, subsequent corrections and the final summary-file write, so it must not be confused with total human production time. The duplicate-check timing currently measures the early check; the final check inside Notion page creation is included in delivery timing.
- **Current V1 decision:** Capture available values with `perf_counter()`, represent unavailable values as `null`, and defer monetary cost calculations because pricing can change.
- **Future improvement:** Establish a repeatable measurement protocol before making productivity, cost or model-performance claims.

## O36 — Explicit request states reduce evidence ambiguity

- **Date / project day:** Day 3
- **Category:** Reliability finding
- **Status:** design decision
- **Observation:** “Request not prepared,” “request prepared,” “API call attempted,” “response received” and “response content unavailable” describe different evidence situations and should not be collapsed into one success claim.
- **Impact:** Precise states improve failure interpretation, especially when configuration, SDK construction, network calls, parsing and response capture fail at different points.
- **Current V1 decision:** Record the latest request state in run summaries and describe unavailable response evidence according to that state without making additional requests.
- **Future improvement:** Extend failure testing around SDK and transport edge cases without weakening the no-retry policy.

## O37 — Reducing manual overhead in AI-assisted development

- **Date / project day:** Week 3 development
- **Category:** Development methodology
- **Status:** observed
- **Observation:** The workflow evolved from executing individual commands and copying terminal output manually, to combining related verification commands into reusable command blocks. Longer outputs can now be redirected into temporary text files and shared directly, and application execution evidence is collected automatically.
- **Impact:** These practices are intended to reduce repetitive manual work while preserving independent verification. The productivity benefit has not been measured, and the workflow changes do not by themselves establish faster or better development.
- **Current V1 decision:** Use these practices for project verification while retaining human review of important results and boundaries.
- **Future improvement:** Compare the resulting productivity with other development approaches under F25, informed by O30, O32 and O33. This documentation observation does not expand the current V1 scope.

## O38 — Conservative error sanitization can remove harmless documentation URLs

- **Date / project day:** Day 3 live testing
- **Category:** Evidence limitation
- **Status:** observed
- **Observation:** Error sanitization intentionally removes URLs conservatively, which can also remove harmless documentation links from failure text.
- **Impact:** Public evidence is safer but may contain less diagnostic context.
- **Current V1 decision:** Prefer conservative sanitization and do not claim that pattern-based rules remove every possible secret.
- **Future improvement:** Refine structured error reporting without exposing credentials or private identifiers.

## O39 — Live invalid-input rejection prevents unnecessary external requests

- **Date / project day:** Day 3 live testing
- **Category:** Live test result
- **Status:** observed
- **Observation:** Test A detected three input validation errors—missing `source_content`, missing `target_audience` and an invalid `duration_seconds` type—and exited with code 1 before reaching an external API.
- **Impact:** Invalid local input does not consume OpenAI or Notion requests.
- **Current V1 decision:** Validate input before client initialization and external calls; preserve the one-file failure evidence.
- **Future improvement:** Include this path in the permanent pytest regression suite.

## O40 — Live duplicate detection prevents unnecessary AI consumption and duplicate delivery

- **Date / project day:** Day 3 live testing
- **Category:** Live test result
- **Status:** observed
- **Observation:** Test B detected `PROJECT-001` in Notion, did not attempt OpenAI generation, created no duplicate page and exited with code 1.
- **Impact:** Early duplicate detection avoids an unnecessary AI request and prevents duplicate delivery for the tested sequential case.
- **Current V1 decision:** Check `project_id` after input validation and retain the second check before Notion page creation.
- **Future improvement:** Concurrency protection remains unguaranteed; see O11.

## O41 — Execution metrics reveal where application time is spent

- **Date / project day:** Day 3 live testing
- **Category:** Measurement result
- **Status:** observed
- **Observation:** Test C measured approximately 7.217 seconds for the OpenAI call, 0.353 seconds for the early Notion duplicate check, 0.692 seconds for Notion delivery and 8.341 seconds for total application execution.
- **Impact:** Stage timings identify the OpenAI request as the largest measured application stage in this run.
- **Current V1 decision:** Preserve metrics in run evidence while treating them as execution measurements, not total human production time or proof of productivity.
- **Future improvement:** F15, F24 and F25; repeat measurements under a defined protocol.

## O42 — Live integration confirms evidence collection and destination delivery

- **Date / project day:** Day 3 live testing
- **Category:** Live test result
- **Status:** observed
- **Observation:** Test C delivered `PROJECT-003` to Notion with four scenes, preserved the original learning objective, matched all source quotes to the supplied content and created all six per-run evidence files.
- **Impact:** The end-to-end path from local input through OpenAI validation and Notion delivery is demonstrated for this assignment.
- **Current V1 decision:** Keep generated records as drafts requiring human review and preserve sanitized destination evidence.
- **Future improvement:** Day 4 regression and failure testing remain.

## O43 — Mathematical duration validation does not ensure realistic narration

- **Date / project day:** Day 3 live testing
- **Category:** Content-quality limitation
- **Status:** potential limitation
- **Observation:** Test C’s scene durations sum correctly, but scene 1 appears particularly demanding for its allocated 10 seconds. Narration feasibility is currently a preliminary human assessment.
- **Impact:** Exact arithmetic compliance does not guarantee that narration, actions and demonstrations fit the available time.
- **Current V1 decision:** Keep deterministic duration-total validation and require human review for feasibility.
- **Future improvement:** F27.

## O44 — A scene may require multiple production shots

- **Date / project day:** Day 3 live testing
- **Category:** Architecture limitation
- **Status:** design decision
- **Observation:** The current structure assigns one shot type to each scene, although production may require multiple shots within one instructional beat.
- **Impact:** The V1 storyboard is simpler to validate and deliver, but it may not represent detailed production planning.
- **Current V1 decision:** Retain one shot type per scene for V1.
- **Future improvement:** F28 and F26.

## O45 — Creative choices can imply unsupported facts

- **Date / project day:** Day 3 human review
- **Category:** Content-quality limitation
- **Status:** observed
- **Observation:** Creative production choices such as shutter sounds or automatic image previews can imply camera behavior that is not established by the supplied source content.
- **Impact:** A visually appealing storyboard can still communicate unsupported factual implications.
- **Current V1 decision:** Distinguish creative editing choices from demonstrated camera behavior and retain human factual review.
- **Future improvement:** F18, F22 and F27.

## O46 — Equivalent inputs can produce different valid structures

- **Date / project day:** Day 3 live testing
- **Category:** Live test result
- **Status:** observed
- **Observation:** A previous successful generation produced five scenes, while Test C produced four scenes using equivalent input and prompt conditions. Both met the structural contract.
- **Impact:** Contract compliance does not imply a fixed scene structure or deterministic creative result.
- **Current V1 decision:** Validate each response independently and make no claim of deterministic output.
- **Future improvement:** F24 and F25.

## O47 — Complete technical data can reduce interface usability

- **Date / project day:** Day 3 Notion review
- **Category:** Interface design observation
- **Status:** observed
- **Observation:** Displaying all database properties simultaneously creates unnecessary visual complexity. Separate Production and Technical views were created in Notion without duplicating the underlying database.
- **Impact:** Different user roles may need different views of the same structured record.
- **Current V1 decision:** Keep one source database and use separate views for presentation; do not add a new interface layer.
- **Future improvement:** F29.

## O48 — Destination schema changes can break API integrations

- **Date / project day:** Day 3 Notion customization
- **Category:** External compatibility risk
- **Status:** potential limitation
- **Observation:** During interface customization, the Notion property `Duration (seconds)` was observed renamed to `Duration (sec)`. The verified follow-up check confirmed restoration of all 13 expected Notion property names and types. This still illustrates a potential compatibility failure because the application uses exact property names; an actual delivery failure was not reproduced.
- **Impact:** External schema changes can break property mapping even when local validation and mocked regression tests pass.
- **Current V1 decision:** Preserve the documented exact property mapping and distinguish local tests from live external schema compatibility checks.
- **Future improvement:** F30.

## O49 — Documentation changes can introduce inconsistencies elsewhere

- **Date / project day:** Day 4
- **Category:** Documentation reliability
- **Status:** observed
- **Observation:** Updating one project document can leave stale status statements, repository maps or cross-references in another document.
- **Impact:** Documentation must be checked as a connected set rather than treated as isolated files.
- **Current V1 decision:** Verify relevant maps, identifiers, links and implementation-status statements after documentation changes.
- **Future improvement:** F31.

## O50 — Untracked files can be missed by ordinary Git diff checks

- **Date / project day:** Day 4
- **Category:** Verification finding
- **Status:** observed
- **Observation:** Standard `git diff --check` does not inspect untracked files. Staged verification later exposed whitespace issues that earlier checks did not report.
- **Impact:** New files need explicit whitespace and content checks before they are considered verified.
- **Current V1 decision:** Check untracked files directly and use staging-aware verification when appropriate.
- **Future improvement:** F31.

## O51 — Manual credential checks depend on human discipline

- **Date / project day:** Day 4
- **Category:** Security limitation
- **Status:** potential limitation
- **Observation:** Manual inspection can reduce accidental credential exposure, but its reliability depends on consistently remembering every relevant location and file type.
- **Impact:** Human review alone may miss a secret in future code, evidence or Git history.
- **Current V1 decision:** Do not access or record real credentials; treat automated secret scanning as a future control.
- **Future improvement:** F32.

## O52 — Test quality matters more than test quantity

- **Date / project day:** Day 4
- **Category:** Testing methodology
- **Status:** design decision
- **Observation:** A large test count is not sufficient if tests exercise the wrong object, make incorrect assumptions or assert only that an exception occurred.
- **Impact:** Meaningful tests need correct inputs, precise boundaries and assertions tied to contract behavior.
- **Current V1 decision:** Prefer focused tests with structured error assertions and independent review.
- **Future improvement:** F25 and F31.

## O53 — Structured validation errors enable precise verification

- **Date / project day:** Day 4
- **Category:** Testing finding
- **Status:** observed
- **Observation:** Pydantic `ValidationError.errors()` exposes field locations and error types, allowing tests to verify the intended failure rather than a human-readable message.
- **Impact:** Tests are more precise and less brittle across wording changes.
- **Current V1 decision:** Use structured location and type assertions where they clarify contract behavior.
- **Future improvement:** Extend this style across remaining permanent test modules.

## O54 — Expected-failure tests preserve known implementation gaps

- **Date / project day:** Day 4
- **Category:** Testing methodology
- **Status:** observed
- **Observation:** A strict `xfail` preserved the known invalid-UTF-8 CLI defect while the application was still uncorrected.
- **Impact:** The gap remained visible without being mistaken for a passing requirement.
- **Current V1 decision:** Use strict expected failures only for confirmed, documented gaps and remove them after correction.
- **Future improvement:** F31.

## O55 — Boundary testing exposed unhandled UnicodeDecodeError

- **Date / project day:** Day 4
- **Category:** Confirmed implementation defect
- **Status:** resolved
- **Observation:** An invalid UTF-8 LLM response file caused an unhandled `UnicodeDecodeError` in the output-validation CLI. A boundary test reproduced it.
- **Impact:** A malformed local file could produce a traceback instead of a controlled exit code and category.
- **Current V1 decision:** Convert the decode failure into a clear validation error and return exit code 1; retain regression tests.
- **Future improvement:** Apply the same boundary discipline to later modules.

## O56 — Exact substring matching does not guarantee quotation completeness

- **Date / project day:** Day 4
- **Category:** Traceability limitation
- **Status:** potential limitation
- **Observation:** A shorter phrase can still be an exact substring even when it omits surrounding punctuation or context. Exact matching also cannot prove that all scene claims are supported.
- **Impact:** Quote validation is a traceability control, not a completeness or factual-accuracy test.
- **Current V1 decision:** Preserve exact substring rules and require human review.
- **Future improvement:** F21 and F22.

## O57 — AI-generated tests require independent verification

- **Date / project day:** Day 4
- **Category:** Development methodology
- **Status:** observed
- **Observation:** A generated test initially assumed that removing terminal punctuation would make a quote invalid, although the shortened text remained an exact substring.
- **Impact:** AI-generated tests can encode incorrect assumptions about contracts and implementation semantics.
- **Current V1 decision:** Review test premises independently and align assertions with the documented rule.
- **Future improvement:** O31, O52 and F25.

## O58 — Strict xfail markers prevent silent stale expectations

- **Date / project day:** Day 4
- **Category:** Testing methodology
- **Status:** observed
- **Observation:** A strict xfail failed the test run if the expected defect unexpectedly passed, preventing a corrected defect from remaining silently classified as expected.
- **Impact:** Expected-failure status remains reviewable and temporary.
- **Current V1 decision:** Use `strict=True` and remove the marker after the implementation is corrected.
- **Future improvement:** F31.

## O59 — A passing mutation test can compare the wrong object

- **Date / project day:** Day 4
- **Category:** Confirmed test defect
- **Status:** resolved
- **Observation:** The original mutation test snapshotted an input dictionary that was never passed to the functions under test, processed a different validated object and still passed.
- **Impact:** The test did not establish that the application preserved the actual input or response objects.
- **Current V1 decision:** Snapshot the actual `InputData` model after contextual validation and the actual `StoryboardResponse` model before final-output construction; retain a separate snapshot of the original response dictionary.
- **Future improvement:** Continue reviewing test subject identity, not only assertion syntax.

## O60 — Each independently accessible boundary needs validation

- **Date / project day:** Day 4
- **Category:** Testing design
- **Status:** design decision
- **Observation:** Input files, LLM response files, validated models, final records and CLI entry points are separate boundaries and can fail differently.
- **Impact:** Passing one boundary test does not establish safe behavior at another boundary.
- **Current V1 decision:** Test local file loading, model validation, contextual checks, final-record construction and CLI error handling separately.
- **Future improvement:** F31 and the Day 4 regression suite.

## O61 — Required fields do not necessarily guarantee meaningful content

- **Date / project day:** Day 4
- **Category:** Contract ambiguity
- **Status:** open question
- **Observation:** Scene content fields are required and strictly typed, but the current contract does not explicitly require non-empty values for visual direction, narration or on-screen text.
- **Impact:** A structurally valid scene can still contain empty creative content.
- **Current V1 decision:** Do not add stricter non-empty rules without contract approval; leave quality review to humans.
- **Future improvement:** Clarify content-quality requirements in a future contract revision.

## O62 — Automated tests can reveal missing business requirements

- **Date / project day:** Day 4
- **Category:** Requirements discovery
- **Status:** observed
- **Observation:** Testing exposed questions about narration feasibility, quote completeness, semantic scene classification and final scene numbering that were not fully represented by the original structural rules.
- **Impact:** Tests can identify requirements gaps, but a discovered question is not automatically authorization to expand V1.
- **Current V1 decision:** Record the ambiguity and preserve the current approved scope.
- **Future improvement:** F27, F28 and F31.

## O63 — Retained defect tests create regression protection

- **Date / project day:** Day 4
- **Category:** Testing outcome
- **Status:** resolved
- **Observation:** After correcting UTF-8 handling and final scene numbering, the tests that exposed those defects were retained and now pass in the complete suite.
- **Impact:** Future changes are less likely to reintroduce the same defects unnoticed.
- **Current V1 decision:** Keep focused regression tests with the permanent suite.
- **Future improvement:** Expand coverage without optimizing for test count alone; see O52 and F31.

## O64 — Technically valid SVG can contain incorrect visual logic

- **Date / project day:** Day 4
- **Category:** Diagram review finding
- **Status:** observed
- **Observation:** The duplicate-detection SVG was XML-valid but incorrectly connected the no-duplicate path to the stop path.
- **Impact:** Syntax validation alone can preserve a conceptually false explanation.
- **Current V1 decision:** Review diagram semantics and visible workflow direction in addition to XML parsing.
- **Future improvement:** F31.

## O65 — Correct numerical data can be shown with misleading proportions

- **Date / project day:** Day 4
- **Category:** Diagram review finding
- **Status:** observed
- **Observation:** The execution-time chart used correct measurements but overstated the remaining processing segment visually.
- **Impact:** A chart can communicate an incorrect relative impression even when its labels contain correct numbers.
- **Current V1 decision:** Calculate bar widths from recorded durations and provide a separate exact-value legend.
- **Future improvement:** Apply visual-data review to future evidence diagrams.

## O66 — Rendering reveals defects that XML validation cannot detect

- **Date / project day:** Day 4
- **Category:** Diagram review finding
- **Status:** observed
- **Observation:** Visual inspection identified clipped text, overlapping labels, unintended black fill and unsupported symbols that XML parsing did not detect.
- **Impact:** SVG verification needs syntax checks plus rendering and conceptual review when a renderer is available.
- **Current V1 decision:** Review meaningful diagrams visually or manually when local rendering is unavailable.
- **Future improvement:** F31.

## O67 — Concrete examples support reusable learning documentation

- **Date / project day:** Day 4
- **Category:** Documentation design
- **Status:** design decision
- **Observation:** Before-and-after code snippets and focused illustrations make defects, corrections and boundaries easier to revisit.
- **Impact:** The research document becomes more useful as a learning resource, although no learning outcome has been measured.
- **Current V1 decision:** Add simplified, clearly labeled examples tied to actual modules, tests and evidence.
- **Future improvement:** Refine the research resource without treating readability improvements as measured educational outcomes.

## O68 — File-existence verification does not establish Markdown link correctness

- **Date / project day:** Day 4
- **Category:** Documentation verification
- **Status:** observed
- **Observation:** A malformed `FUTURE_DEVELOPMENT.md` link containing an editing placeholder remained after a reported file-existence verification. The target file existed, but the Markdown link itself was not correctly formed.
- **Impact:** Checking that a local target exists is a different operation from checking Markdown link syntax and rendering semantics.
- **Current V1 decision:** Perform both checks separately for research documentation and distinguish their results.
- **Future improvement:** F31.

## O69 — Precise terminology matters for reusable learning material

- **Date / project day:** Day 4
- **Category:** Documentation and testing terminology
- **Status:** design decision
- **Observation:** The project’s non-mutation test checks whether actual validated objects remain unchanged. This is different from mutation testing, where test subjects are deliberately modified to evaluate test strength.
- **Impact:** Imprecise terminology can teach the wrong engineering technique and make test claims difficult to interpret.
- **Current V1 decision:** Use “non-mutation check” for the project test and reserve “mutation testing” for the established testing technique.
- **Future improvement:** Keep project-specific examples explicitly labeled as simplified; see F31.

## O70 — Programming explanations support knowledge transfer

- **Date / project day:** Day 4
- **Category:** Documentation design
- **Status:** design decision
- **Observation:** Explaining concepts such as references, strict types, structured errors, fixtures and SVG verification alongside project-specific defects is intended to make the research document reusable for future learning and knowledge transfer.
- **Impact:** The document can connect implementation decisions to underlying programming concepts, but no educational outcome has been measured.
- **Current V1 decision:** Keep the technical learning section concise, project-linked and explicit about illustrative snippets and limitations.
- **Future improvement:** Continue refining the learning resource without treating documentation changes as measured learning gains; see O67 and F31.

## O71 — Documentation is a parallel engineering activity

- **Date / project day:** Day 4
- **Category:** Development methodology
- **Status:** design decision
- **Observation:** Discoveries, corrections, technical concepts and verification results are preserved alongside application development rather than reconstructed afterward.
- **Impact:** Documentation can preserve context and support later review, but its effects on learning outcomes and productivity have not been measured.
- **Current V1 decision:** Maintain observations, evidence references, verification history and useful illustrations in parallel with implementation work.
- **Future improvement:** Continue the methodology only where it adds understanding or traceability; do not expand documentation for trivial changes.
