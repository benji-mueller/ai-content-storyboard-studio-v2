# Verification History

This record separates the coding assistant’s reported result from independent verification. It preserves known findings without inventing timestamps, durations or unrecorded test outcomes.

## Input validation test suite

- **Coding assistant’s reported result:** A permanent pytest suite was created and later refined for the input contract, including strict integers, missing fields, types, files and non-mutation behavior.
- **Independent verification result:** 78 tests were first confirmed passing; the refined suite was later confirmed with 104 passing tests.
- **Discovered issue:** No additional defect is recorded for this cycle.
- **Correction:** Tests were strengthened with structured Pydantic error checks, null values, invalid UTF-8, object types and mutation protection.
- **Subsequent verification:** The refined 104-test result was independently confirmed.
- **Remaining limitations:** Tests cover the documented local input boundary and do not prove external-system behavior.

## Output validation test suite

- **Coding assistant’s reported result:** Output validation tests covered structural, contextual, status and final-record behavior.
- **Independent verification result:** 183 tests passed with one expected failure.
- **Discovered issue:** The output CLI exposed an unhandled `UnicodeDecodeError`; direct final-record validation also accepted invalid scene numbering; one mutation test compared an object that had not been processed; null quotes did not distinguish factual scenes from purely creative scenes.
- **Correction:** UTF-8 handling and final-record numbering were corrected; the mutation test was rewritten around actual model snapshots; the null-quote limitation was documented without adding a heuristic classifier.
- **Subsequent verification:** The corrected combined suite was reported and independently confirmed with 199 passing tests and no expected failures.
- **Remaining limitations:** Exact quote matching does not establish factual accuracy, and semantic scene classification remains a human responsibility.

## Incorrect non-mutation test

- **Coding assistant’s reported result:** The original test passed while comparing an original dictionary with its own snapshot.
- **Independent verification result:** Review identified that the dictionary had not been passed to the functions under test.
- **Discovered issue:** The test did not establish that the actual `InputData` or response models were preserved.
- **Correction:** Snapshots now use the actual validated models’ `model_dump()` values, with the original response dictionary checked separately.
- **Subsequent verification:** The corrected test behavior was included in the passing output-validation suite.
- **Remaining limitations:** The check covers non-mutation during final output construction, not every earlier validation operation; it is not mutation testing.

## UTF-8 defect

- **Coding assistant’s reported result:** The invalid UTF-8 boundary case was initially recorded as a strict expected failure.
- **Independent verification result:** The expected failure was reproduced.
- **Discovered issue:** The output CLI allowed `UnicodeDecodeError` to escape instead of returning a clear failure.
- **Correction:** Controlled decode handling was added for response and original-input files, and the xfail marker was removed.
- **Subsequent verification:** The corrected behavior passed as a normal regression test in the combined suite.
- **Remaining limitations:** This verifies local file decoding behavior, not malformed or truncated content returned by a live SDK response.

## Final scene-number validation

- **Coding assistant’s reported result:** Upstream storyboard validation enforced sequential scene numbering.
- **Independent verification result:** Direct validation of a final output record accepted duplicate, skipped, reversed or incorrectly starting scene numbers.
- **Discovered issue:** The downstream final-record boundary did not repeat the required consecutive-number rule.
- **Correction:** Final-output validation reused the sequential numbering requirement and tests were added for all four invalid patterns.
- **Subsequent verification:** The corrected behavior was included in the passing combined suite.
- **Remaining limitations:** This protects the validated application boundary but does not assess the educational quality of scene ordering.

## Initial research document

- **Coding assistant’s reported result:** The initial research document and its first set of diagrams were prepared as a thematic learning record.
- **Independent verification result:** The research ZIP review confirmed 63 observation IDs, 32 future-development IDs and 13 embedded SVG files.
- **Discovered issue:** The document and diagrams required further rendered and conceptual review; XML checks alone did not detect visual defects.
- **Correction:** Diagrams and research explanations were refined, with observations added for visual and conceptual verification.
- **Subsequent verification:** The second review reported successful rendering of all 14 SVG files after corrections.
- **Remaining limitations:** The initial review did not establish that all Markdown links were correctly formed or that every diagram was embedded.

## Research document V2

- **Coding assistant’s reported result:** A subsequent research revision corrected diagram logic, added the technical learning material, fixed the malformed Markdown link, clarified the mutation case study and added diagrams 15 and 16.
- **Independent verification result:** The review reported successful rendering of all 16 SVG files, while identifying that only 15 were embedded in the research document.
- **Discovered issue:** Diagram 16 was present but not directly embedded; file-existence checking had also been shown to be distinct from Markdown syntax checking.
- **Correction:** Diagram 16 was embedded, a linked table of contents and technical explanations were added, and O68–O70 were recorded.
- **Subsequent verification:** This refinement adds the illustration index, verification history and diagrams 17–22; XML and link checks are performed locally.
- **Remaining limitations:** This environment does not independently claim rendered-image inspection for the new diagrams.

## Research document V3

- **Coding assistant’s reported result:** Not previously recorded as a separate completed review cycle in the available project notes.
- **Independent verification result:** No separate V3 result is asserted here.
- **Discovered issue:** The distinction between a reported result and an independently verified result needed to remain explicit.
- **Correction:** This history labels unverified V3 fields rather than inferring a result from later documentation.
- **Subsequent verification:** The current documentation checks cover Markdown links, embedded image paths, SVG XML, identifier uniqueness and whitespace.
- **Remaining limitations:** Rendered-image inspection and any future V3 review must be recorded when actually performed.

## Clean-environment reproducibility

- **Coding assistant’s reported result:** The publication-intended files were copied to `/tmp/ai-content-storyboard-clean-WNFSyS`, a new Python 3.11.7 virtual environment was created, dependencies were installed solely from `requirements.txt`, and `pip check` reported no broken requirements.
- **Independent verification result:** The same isolated project passed the full suite with 375 tests in 1.06 seconds and exit code 0. The valid and invalid input CLIs, OpenAI dry-run, saved response validation and simulated failure generator also succeeded. Five newly generated simulated failure summaries and their reached-stage artifacts were confirmed.
- **Discovered issue:** macOS generated harmless `.DS_Store` files in the temporary environment; they were not publication artifacts. No `.env` was present, and all four application configuration variables were removed from verification processes.
- **Correction:** No application correction was required. The temporary environment was kept separate from the repository, and the generated `.DS_Store` files were treated as environmental noise.
- **Subsequent verification:** Codex’s clean-environment run reported 375 passed in 2.70 seconds. Independent verification subsequently reported 375 passed in 1.06 seconds with exit code 0.
- **Remaining limitations:** This verifies offline reproducibility only. No live OpenAI or Notion request was made, and remote GitHub Actions execution remains pending.
