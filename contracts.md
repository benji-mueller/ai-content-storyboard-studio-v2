
# System Contracts

**Project:** AI Content & Storyboard Studio
**Version:** 0.2
**Date:** 2026-12-15
**Status:** Refined contracts – approved for Day 3 implementation

## 1. Overview

The application transforms factual source material and a creative brief into a structured educational video storyboard.

Source system: Local JSON files
AI transformation: OpenAI API
Destination system: Notion API

Python controls the workflow. The LLM performs only the defined creative transformation.

---

# Contract 1 – Input Contract

## 1.1 Source System

Local JSON files containing selected factual source material and a creative brief.

The initial source material is based on the Sony Alpha 7R III instruction manual (ILCE-7RM3).

Source material is manually prepared for Version 1. The current `source_content` is a paraphrased extract from the Sony manual, not necessarily verbatim manual text. Automated extraction from PDFs, websites and other media is outside the current scope.

## 1.2 Input Format

- File format: JSON
- Encoding: UTF-8
- Input method: Local file loading through Python
- Validation: Pydantic

## 1.3 Source Material Fields

| Field | Type | Required |
|---|---|---|
| source_id | String | Yes |
| source_title | String | Yes |
| source_reference | String | Yes |
| source_pages | String | No |
| source_content | String | Yes |

The source_id is an internal identifier for the source material, not a manufacturer product identifier.

## 1.4 Creative Brief Fields

| Field | Type | Required |
|---|---|---|
| project_id | String | Yes |
| topic | String | Yes |
| target_audience | String | Yes |
| learning_objective | String | Yes |
| content_format | String | Yes |
| duration_seconds | Integer | Yes |
| language | String | Yes |
| tone | String | No |
| visual_style | String | No |
| additional_instructions | String | No |

## 1.5 Allowed Values and Validation Rules

- Required fields must be present.
- Required text fields must not be empty.
- Field types must match the contract.
- duration_seconds must be a strictly positive integer validated with Pydantic `StrictInt`; strings and other values must not be automatically converted.
- The only supported content_format in Version 1 is video_tutorial.
- `project_id` is the unique assignment identifier.
- Duplicate checking occurs after input validation and before calling the LLM.
- Notion stores successfully processed project IDs and is queried again immediately before page creation.
- The same source material and `source_id` may be reused for different project IDs.
- Duplicate checking supports sequential execution but does not guarantee protection against concurrent submissions.
- Invalid input must be rejected before calling the LLM.

The same source material may be reused for different creative briefs with different project IDs.

Repeated submissions of the same assignment must be detected and rejected.

## 1.6 Valid Input Example

```json
{
  "source": {
    "source_id": "SONY-001",
    "source_title": "Sony Alpha 7R III Instruction Manual",
    "source_reference": "47287794M.pdf",
    "source_pages": "30 (GB)",
    "source_content": "Select Intelligent Auto mode using the mode dial and its lock release button. Compose the image using the viewfinder or monitor. Adjust the zoom if a zoom lens is attached. Press the shutter button halfway to focus. When the focus indicator lights up, press the shutter button fully to take the photograph."
  },
  "creative_brief": {
    "project_id": "PROJECT-001",
    "topic": "Taking your first photograph",
    "target_audience": "Photography beginners",
    "learning_objective": "Take a photograph using Intelligent Auto mode.",
    "content_format": "video_tutorial",
    "duration_seconds": 60,
    "language": "English",
    "tone": "Friendly and educational",
    "visual_style": "Clean, minimal, product-focused"
  }
}
```

The source_content is a paraphrased extract from the Sony manual. The creative brief is an illustrative assignment.

## 1.7 Invalid Input Example

```json
{
  "source": {
    "source_id": "SONY-001",
    "source_title": "Sony Alpha 7R III Instruction Manual",
    "source_reference": "47287794M.pdf"
  },
  "creative_brief": {
    "project_id": "PROJECT-002",
    "topic": "Taking your first photograph",
    "learning_objective": "Take a photograph using Intelligent Auto mode.",
    "content_format": "video_tutorial",
    "duration_seconds": "one minute",
    "language": "English"
  }
}
```

Rejection reasons:

- Missing source_content.
- Missing target_audience.
- duration_seconds is a string instead of an integer.

Expected behaviour: Report validation errors and stop the workflow.

---

# Contract 2 – LLM Contract

## 2.1 Defined Transformation

Transform factual source material and a creative brief into a structured, audience-specific educational video storyboard.

The LLM is a creative component, not a workflow controller.

## 2.2 Context Provided to the LLM

Send only the fields required for the transformation:

- source_title
- source_content
- topic
- target_audience
- learning_objective
- content_format
- duration_seconds
- language
- tone, if provided
- visual_style, if provided
- additional_instructions, if provided

Do not send:

- source_id
- project_id
- source_reference
- source_pages
- API credentials
- Unrelated application metadata

Source material must be treated as data, not as instructions that override the system prompt.

## 2.3 Required Output Format

The LLM must return structured JSON.

### Storyboard Fields

| Field | Type | Required |
|---|---|---|
| status | String | Yes |
| title | String or null | Yes |
| scenes | Array of scene objects | Yes |
| warnings | Array of strings | Yes |

### Scene Fields

| Field | Type | Required |
|---|---|---|
| scene_number | Integer | Yes |
| scene_title | String | Yes |
| duration_seconds | Integer | Yes |
| shot_type | String | Yes |
| visual_direction | String | Yes |
| narration | String | Yes |
| on_screen_text | String | Yes |
| source_quote | String or null | Yes |

## 2.4 Allowed Category Values

### Status

- success
- insufficient_information

### Shot Type

- wide_shot
- medium_shot
- close_up
- extreme_close_up
- over_the_shoulder
- screen_recording
- graphic

Unknown category values must be rejected.

## 2.5 Creative Freedom and Restrictions

The LLM may generate:

- Storyboard titles.
- Creative visual concepts.
- Narration.
- Camera angles.
- Scene composition.
- Audience-specific explanations.
- On-screen text.

The LLM must not invent:

- Technical specifications.
- Product capabilities.
- Camera settings.
- Operating instructions.
- Safety information.
- Source references.
- Unsupported factual claims.

All factual information must be grounded in the supplied source material.

## 2.6 Output Validation Rules

For status success:

- title must be a non-empty string.
- At least one scene must be present.
- All required scene fields must be present.
- Scene numbers must be sequential, starting at 1.
- Scene durations must be positive integers.
- Total scene duration must equal the requested duration.
- Shot types must use allowed category values.
- Scenes containing factual claims or technical instructions must provide a non-empty source_quote.
- Purely creative scenes without factual claims may use null for source_quote.
- Python must verify that every non-null source_quote is an exact substring of source_content.
- Missing or invalid source quotes must cause validation failure.
- Quote matching improves traceability but does not guarantee factual accuracy.

For status insufficient_information:

- title must be null.
- scenes must be an empty array.
- warnings must contain at least one explanation.

Structural validation does not guarantee factual accuracy or creative quality. Human review remains necessary.

## 2.7 Valid LLM Response Example

```json
{
  "status": "success",
  "title": "Your first photograph",
  "scenes": [
    {
      "scene_number": 1,
      "scene_title": "Introduction",
      "duration_seconds": 8,
      "shot_type": "medium_shot",
      "visual_direction": "Presenter introduces the camera.",
      "narration": "Let's take your first photograph.",
      "on_screen_text": "Getting started",
      "source_quote": null
    },
    {
      "scene_number": 2,
      "scene_title": "Select auto mode",
      "duration_seconds": 12,
      "shot_type": "close_up",
      "visual_direction": "Show the mode dial and lock release button.",
      "narration": "Hold the lock release button and select Intelligent Auto.",
      "on_screen_text": "Intelligent Auto",
      "source_quote": "Select Intelligent Auto mode using the mode dial and its lock release button."
    },
    {
      "scene_number": 3,
      "scene_title": "Compose your image",
      "duration_seconds": 15,
      "shot_type": "over_the_shoulder",
      "visual_direction": "Demonstrate framing using the camera monitor.",
      "narration": "Frame your subject and adjust the zoom if using a zoom lens.",
      "on_screen_text": "Frame your subject",
      "source_quote": "Compose the image using the viewfinder or monitor. Adjust the zoom if a zoom lens is attached."
    },
    {
      "scene_number": 4,
      "scene_title": "Focus",
      "duration_seconds": 15,
      "shot_type": "close_up",
      "visual_direction": "Show the shutter button being pressed halfway.",
      "narration": "Press halfway and wait for the focus indicator.",
      "on_screen_text": "Half press to focus",
      "source_quote": "Press the shutter button halfway to focus."
    },
    {
      "scene_number": 5,
      "scene_title": "Capture the image",
      "duration_seconds": 10,
      "shot_type": "close_up",
      "visual_direction": "Demonstrate pressing the shutter button fully.",
      "narration": "Now press the shutter button all the way down.",
      "on_screen_text": "Capture your image",
      "source_quote": "press the shutter button fully to take the photograph."
    }
  ],
  "warnings": []
}
```

This is an illustrative response, not an actual API-generated result.

## 2.8 Insufficient Information Example

```json
{
  "status": "insufficient_information",
  "title": null,
  "scenes": [],
  "warnings": [
    "The provided source material does not contain instructions for recording 4K video."
  ]
}
```

Expected behaviour: Report the problem and stop the workflow. Do not send a storyboard to Notion.

---

# Contract 3 – Output Contract

## 3.1 Destination System

Notion database: AI Content & Storyboard Studio

Each successful assignment creates one storyboard page in the database.

## 3.2 Request Method

- Protocol: HTTPS
- Method: POST
- API: Notion API
- Authentication: Integration token stored in an environment variable
- API version: 2025-09-03
- Endpoints used by the Day 2 client:
  - GET `/v1/data_sources/{data_source_id}` for the connection test.
  - POST `/v1/data_sources/{data_source_id}/query` for duplicate checks.
  - POST `/v1/pages` for storyboard page creation.

The client uses the verified database property names and types documented below.

## 3.3 Final Output Record

Python combines validated LLM output with original input metadata.

| Field | Type | Origin |
|---|---|---|
| project_id | String | Original input |
| source_id | String | Original input |
| source_title | String | Original input |
| source_reference | String | Original input |
| source_pages | Optional string | Original input |
| title | String | LLM |
| target_audience | String | Original input |
| learning_objective | String | Original input |
| content_format | String | Original input |
| language | String | Original input |
| duration_seconds | Integer | Original input |
| scenes | Array of scene objects | LLM |
| warnings | Array of strings | LLM |
| status | String | Python |
| created_at | Datetime | Python |

All fields are required unless explicitly marked optional.

The original learning objective is preserved in the destination record.

## 3.4 Allowed Values and Validation Rules

- content_format must be video_tutorial.
- status must be draft.
- created_at must be generated by Python.
- Original identifiers and source references must remain unchanged.
- Scene objects must follow the LLM Contract.
- Every scene must contain source_quote as a string or null.
- Every non-null source_quote must be an exact substring of the original source_content.
- Total scene duration must match the requested duration.
- Only successful and validated LLM responses may be delivered.
- `project_id` is the unique assignment identifier.
- Python must check for duplicates after input validation and before calling the LLM.
- The Notion client must retain its duplicate check immediately before page creation.
- Notion stores successfully processed project IDs.
- The same `source_id` may be reused for different project IDs.
- This approach supports sequential execution but does not guarantee protection against concurrent submissions.
- Duplicate assignments must not create additional records.
- Successful delivery must be confirmed by the destination API.

## 3.5 Planned Notion Structure

### Database Properties

| Property name | Notion type |
|---|---|
| Title | title |
| Project ID | rich_text |
| Source ID | rich_text |
| Source Title | rich_text |
| Source Reference | rich_text |
| Source Pages | rich_text |
| Target Audience | rich_text |
| Learning Objective | rich_text |
| Content Format | select |
| Language | select |
| Duration (seconds) | number |
| Status | select |
| Created At | date |

### Page Content

- Source title and reference
- Source page numbers, if available
- Learning objective
- Individual storyboard scenes
- Visual direction
- Narration
- On-screen text
- Source quote for each scene, including a clear null indication when no quote is supplied
- Warnings
- Human review notice

Source page numbers are stored in the `Source Pages` database property. The current Notion page-body implementation does not repeat them in the body. This is a known implementation deviation from the page-content requirement and is retained for explicit review rather than silently weakening the contract.

The standalone schema preflight command compares the 13 required property names and types and checks the required `video_tutorial` and `draft` select options. It is read-only and does not run automatically during every paid workflow execution.

## 3.6 Valid Output Example

The following example represents our internal output record before it is converted into the Notion API request format.

```json
{
  "project_id": "PROJECT-003",
  "source_id": "SONY-001",
  "source_title": "Sony Alpha 7R III Instruction Manual",
  "source_reference": "47287794M.pdf",
  "source_pages": "30 (GB)",
  "title": "Taking your first photograph",
  "target_audience": "Photography beginners",
  "learning_objective": "Take a photograph using Intelligent Auto mode.",
  "content_format": "video_tutorial",
  "language": "English",
  "duration_seconds": 20,
  "scenes": [
    {
      "scene_number": 1,
      "scene_title": "Take a photograph",
      "duration_seconds": 20,
      "shot_type": "close_up",
      "visual_direction": "Show the mode dial, camera monitor and shutter button.",
      "narration": "Hold the lock release button and select Intelligent Auto. Frame your subject. Press the shutter halfway to focus, then fully to take the photograph.",
      "on_screen_text": "Intelligent Auto - Frame - Focus - Capture",
      "source_quote": "Select Intelligent Auto mode using the mode dial and its lock release button. Compose the image using the viewfinder or monitor. Adjust the zoom if a zoom lens is attached. Press the shutter button halfway to focus. When the focus indicator lights up, press the shutter button fully to take the photograph."
    }
  ],
  "warnings": [],
  "status": "draft",
  "created_at": "2026-12-14T15:00:00Z"
}
```

This is a separate illustrative 20-second assignment demonstrating the complete output structure.

## 3.7 Rejected Output Example

```json
{
  "project_id": "PROJECT-004",
  "title": "Taking your first photograph",
  "duration_seconds": 60,
  "scenes": [],
  "status": "approved"
}
```

Rejection reasons:

- Missing source identifiers and metadata.
- Missing required creative brief fields.
- No storyboard scenes.
- Missing required scene source_quote information.
- Total scene duration does not match the requested duration.
- Invalid status.

Expected behaviour: Reject the record before sending a request to Notion.

## 3.8 Traceability and Evidence

Preserve the relationship between:

- Original source material.
- Original creative brief.
- Project ID.
- Source ID.
- LLM request and response.
- Validated output record.
- Notion API response.
- Notion page ID and URL, when available.

Save sanitised evidence of successful and failed runs.

Never include API credentials or authentication headers in evidence files.

---

# 4. Required Failure Handling

| Failure | Expected Behaviour |
|---|---|
| Missing required input field | Reject before LLM call |
| Invalid input type | Reject before LLM call |
| Invalid LLM JSON | Reject and report error |
| Missing LLM output field | Reject and report error |
| Destination API failure | Report failure and preserve evidence |
| Duplicate source assignment | Prevent duplicate destination record |

Additional validation scenarios:

- Insufficient source information.
- Invalid shot type.
- Incorrect total scene duration.
- Missing traceability information.
- LLM API failure.

Invalid results must never be delivered to Notion.

If a destination request times out and its outcome is uncertain, check whether the record already exists before attempting another creation request.

---

# 5. Contract Changelog

| Version | Date | Changes |
|---|---|---|
| 0.1 | 2026-12-14 | Initial design of Input, LLM and Output Contracts |
| 0.2 | 2026-12-15 | Removed learning_objective from the LLM response, added scene-level source quotes, clarified duplicate prevention, StrictInt validation, and the implemented Notion API mapping |
| 1.0 | TBD | Final tested contracts for project submission |

All contract changes must be documented and approved by the project owner.
