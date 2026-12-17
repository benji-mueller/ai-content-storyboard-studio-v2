"""Small Notion API client for storyboard delivery."""

import argparse
import json
import os
import sys
from pathlib import Path
from typing import Any

import requests
from dotenv import load_dotenv
from pydantic import ValidationError

from .output_validation import FinalOutputRecord
from .error_formatting import format_validation_error, safe_file_label


NOTION_API_BASE_URL = "https://api.notion.com/v1"
NOTION_API_VERSION = "2025-09-03"
REQUEST_TIMEOUT_SECONDS = 15

EXPECTED_DATA_SOURCE_PROPERTIES = {
    "Title": "title",
    "Project ID": "rich_text",
    "Source ID": "rich_text",
    "Source Title": "rich_text",
    "Source Reference": "rich_text",
    "Source Pages": "rich_text",
    "Target Audience": "rich_text",
    "Learning Objective": "rich_text",
    "Content Format": "select",
    "Language": "select",
    "Duration (seconds)": "number",
    "Status": "select",
    "Created At": "date",
}

REQUIRED_SELECT_OPTIONS = {
    "Content Format": {"video_tutorial"},
    "Status": {"draft"},
}

KNOWN_NOTION_PROPERTY_TYPES = {"title", "rich_text", "select", "number", "date"}


class NotionClientError(Exception):
    """Raised when configuration, communication, or Notion validation fails."""


class NotionClient:
    """Reusable client for the storyboard Notion data source."""

    def __init__(
        self,
        api_key: str | None = None,
        data_source_id: str | None = None,
        timeout: int = REQUEST_TIMEOUT_SECONDS,
    ) -> None:
        load_dotenv()

        self.api_key = api_key or os.getenv("NOTION_API_KEY")
        self.data_source_id = data_source_id or os.getenv("NOTION_DATA_SOURCE_ID")
        self.timeout = timeout

        missing_configuration = []
        if not self.api_key:
            missing_configuration.append("NOTION_API_KEY")
        if not self.data_source_id:
            missing_configuration.append("NOTION_DATA_SOURCE_ID")
        if missing_configuration:
            names = ", ".join(missing_configuration)
            raise NotionClientError(f"Missing required configuration: {names}")

        self.session = requests.Session()
        self.session.headers.update(
            {
                "Authorization": f"Bearer {self.api_key}",
                "Notion-Version": NOTION_API_VERSION,
                "Content-Type": "application/json",
            }
        )

    def _request(
        self,
        method: str,
        endpoint: str,
        payload: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        """Send one request and return its JSON response.

        This method intentionally does not retry requests. Retrying page creation
        after an uncertain result could create a duplicate Notion page.
        """

        url = f"{NOTION_API_BASE_URL}{endpoint}"
        try:
            response = self.session.request(
                method=method,
                url=url,
                json=payload,
                timeout=self.timeout,
            )
        except requests.Timeout as error:
            raise NotionClientError("Notion request timed out") from error
        except requests.ConnectionError as error:
            raise NotionClientError("Could not connect to Notion") from error
        except requests.RequestException as error:
            raise NotionClientError("Notion request failed") from error

        if not 200 <= response.status_code < 300:
            raise NotionClientError(
                f"Notion returned HTTP {response.status_code} for {method} request"
            )

        try:
            response_data = response.json()
        except ValueError as error:
            raise NotionClientError("Notion returned an invalid JSON response") from error

        if not isinstance(response_data, dict):
            raise NotionClientError("Notion returned an unexpected response format")
        return response_data

    def test_connection(self) -> dict[str, Any]:
        """Read the configured data source to verify the connection."""

        return self._request("GET", f"/data_sources/{self.data_source_id}")

    def verify_schema(self) -> dict[str, Any]:
        """Compare the configured data source schema with the delivery contract."""

        response = self.test_connection()
        properties = response.get("properties")
        if not isinstance(properties, dict):
            return {
                "compatible": False,
                "matching_properties": [],
                "missing_properties": sorted(EXPECTED_DATA_SOURCE_PROPERTIES),
                "incorrect_property_types": {},
                "malformed_properties": [],
                "missing_required_options": {},
                "additional_property_count": 0,
                "error": "Data source schema did not contain a properties object",
            }

        missing_properties = [
            name for name in EXPECTED_DATA_SOURCE_PROPERTIES if name not in properties
        ]
        incorrect_property_types: dict[str, dict[str, str | None]] = {}
        malformed_properties: list[str] = []
        matching_properties: list[str] = []

        for name, expected_type in EXPECTED_DATA_SOURCE_PROPERTIES.items():
            if name not in properties:
                continue
            property_data = properties[name]
            if not isinstance(property_data, dict):
                malformed_properties.append(name)
                continue
            actual_type = property_data.get("type")
            if actual_type != expected_type:
                incorrect_property_types[name] = {
                    "expected": expected_type,
                    "actual": (
                        actual_type
                        if actual_type in KNOWN_NOTION_PROPERTY_TYPES
                        else "<unexpected-type>"
                    ),
                }
            else:
                matching_properties.append(name)

        missing_required_options: dict[str, list[str]] = {}
        for name, required_options in REQUIRED_SELECT_OPTIONS.items():
            property_data = properties.get(name)
            select_data = property_data.get("select") if isinstance(property_data, dict) else None
            options = select_data.get("options") if isinstance(select_data, dict) else None
            option_names = {
                option.get("name")
                for option in options
                if isinstance(option, dict) and isinstance(option.get("name"), str)
            } if isinstance(options, list) else set()
            missing = sorted(required_options - option_names)
            if missing:
                missing_required_options[name] = missing

        additional_property_count = sum(
            name not in EXPECTED_DATA_SOURCE_PROPERTIES for name in properties
        )
        compatible = not (
            missing_properties
            or incorrect_property_types
            or malformed_properties
            or missing_required_options
        )
        return {
            "compatible": compatible,
            "matching_properties": sorted(matching_properties),
            "missing_properties": sorted(missing_properties),
            "incorrect_property_types": incorrect_property_types,
            "malformed_properties": sorted(malformed_properties),
            "missing_required_options": missing_required_options,
            "additional_property_count": additional_property_count,
        }

    def _find_existing_project(self, project_id: str) -> dict[str, Any]:
        """Query Notion for the project ID used as the unique assignment key."""

        return self._request(
            "POST",
            f"/data_sources/{self.data_source_id}/query",
            payload={
                "filter": {
                    "property": "Project ID",
                    "rich_text": {"equals": project_id},
                },
                "page_size": 1,
            },
        )

    def project_exists(self, project_id: str) -> bool:
        """Return whether Notion already contains the given project assignment."""

        response = self._find_existing_project(project_id)
        results = response.get("results")
        if not isinstance(results, list):
            raise NotionClientError(
                "Notion duplicate query returned an unexpected response structure"
            )
        if any(not isinstance(result, dict) for result in results):
            raise NotionClientError(
                "Notion duplicate query returned an invalid results collection"
            )
        return bool(results)

    def create_storyboard(self, output_record: dict[str, Any]) -> dict[str, Any]:
        """Create one storyboard page after checking for a duplicate project ID."""

        validated_record = self._validate_output_record(output_record)
        project_id = validated_record.project_id

        # If this query fails, _request raises and page creation never runs.
        if self.project_exists(project_id):
            raise NotionClientError(
                f"Duplicate assignment rejected: project_id '{project_id}' already exists"
            )

        record = validated_record.model_dump(mode="json")
        payload = {
            "parent": {"data_source_id": self.data_source_id},
            "properties": self._build_properties(record),
            "children": self._build_page_content(record),
        }
        response = self._request("POST", "/pages", payload=payload)
        self._validate_page_creation_response(response)
        return response

    @staticmethod
    def _validate_page_creation_response(response: dict[str, Any]) -> None:
        """Require a meaningful confirmation that a Notion page was created."""

        if response.get("object") != "page":
            raise NotionClientError(
                "Notion page creation was not confirmed: response object was not 'page'"
            )
        page_id = response.get("id")
        if not isinstance(page_id, str) or not page_id.strip():
            raise NotionClientError(
                "Notion page creation was not confirmed: response contained no valid page ID"
            )

    @staticmethod
    def _validate_output_record(output_record: dict[str, Any]) -> FinalOutputRecord:
        try:
            return FinalOutputRecord.model_validate(output_record)
        except ValidationError as error:
            raise NotionClientError(
                f"Output record validation failed:\n{format_validation_error(error)}"
            ) from error

    @staticmethod
    def _rich_text_property(value: str | None) -> dict[str, list[dict[str, Any]]]:
        if value is None or value == "":
            return {"rich_text": []}
        return {"rich_text": NotionClient._text_rich_content(value)}

    @staticmethod
    def _build_properties(record: dict[str, Any]) -> dict[str, Any]:
        return {
            "Title": {
                "title": NotionClient._text_rich_content(record["title"])
            },
            "Project ID": NotionClient._rich_text_property(record["project_id"]),
            "Source ID": NotionClient._rich_text_property(record["source_id"]),
            "Source Title": NotionClient._rich_text_property(record["source_title"]),
            "Source Reference": NotionClient._rich_text_property(record["source_reference"]),
            "Source Pages": NotionClient._rich_text_property(record.get("source_pages")),
            "Target Audience": NotionClient._rich_text_property(record["target_audience"]),
            "Learning Objective": NotionClient._rich_text_property(
                record["learning_objective"]
            ),
            "Content Format": {"select": {"name": record["content_format"]}},
            "Language": {"select": {"name": record["language"]}},
            "Duration (seconds)": {"number": record["duration_seconds"]},
            "Status": {"select": {"name": record["status"]}},
            "Created At": {"date": {"start": record["created_at"]}},
        }

    @staticmethod
    def _text_rich_content(text: str) -> list[dict[str, Any]]:
        """Split long text into Notion-sized rich-text chunks."""

        chunk_size = 2000
        return [
            {"type": "text", "text": {"content": text[index : index + chunk_size]}}
            for index in range(0, len(text), chunk_size)
        ] or [{"type": "text", "text": {"content": ""}}]

    @classmethod
    def _paragraph(cls, text: str) -> dict[str, Any]:
        return {
            "object": "block",
            "type": "paragraph",
            "paragraph": {"rich_text": cls._text_rich_content(text)},
        }

    @classmethod
    def _heading(cls, text: str, level: int = 2) -> dict[str, Any]:
        block_type = f"heading_{level}"
        return {
            "object": "block",
            "type": block_type,
            block_type: {"rich_text": cls._text_rich_content(text)},
        }

    @classmethod
    def _build_page_content(cls, record: dict[str, Any]) -> list[dict[str, Any]]:
        children = [
            cls._heading("Source and learning objective"),
            cls._paragraph(f"Source: {record['source_title']}"),
            cls._paragraph(f"Reference: {record['source_reference']}"),
            cls._paragraph(f"Learning objective: {record['learning_objective']}"),
            cls._heading("Storyboard scenes"),
        ]

        for scene in record["scenes"]:
            source_quote = (
                scene["source_quote"]
                if scene["source_quote"] is not None
                else "[No source quote supplied]"
            )
            scene_text = (
                f"Scene {scene['scene_number']}: {scene['scene_title']} "
                f"({scene['duration_seconds']} seconds)\n"
                f"Shot type: {scene['shot_type']}\n"
                f"Visual direction: {scene['visual_direction']}\n"
                f"Narration: {scene['narration']}\n"
                f"On-screen text: {scene['on_screen_text']}\n"
                f"Source quote: {source_quote}"
            )
            children.append(cls._paragraph(scene_text))

        children.append(cls._heading("Warnings"))
        if record["warnings"]:
            for warning in record["warnings"]:
                children.append(cls._paragraph(f"Warning: {warning}"))
        else:
            children.append(cls._paragraph("None"))

        children.append(cls._paragraph("Human review required before publication."))
        return children


def load_output_record(file_path: str | Path) -> dict[str, Any]:
    """Load an output record from a local JSON file."""

    path = Path(file_path)
    try:
        with path.open("r", encoding="utf-8") as input_file:
            record = json.load(input_file)
    except FileNotFoundError as error:
        raise NotionClientError(f"Output record file not found: {safe_file_label()}") from error
    except json.JSONDecodeError as error:
        raise NotionClientError(
            f"Malformed JSON in output record: {safe_file_label()}"
        ) from error
    except UnicodeDecodeError as error:
        raise NotionClientError("Output record is not valid UTF-8") from error
    except OSError as error:
        raise NotionClientError(
            f"Could not read output record {safe_file_label()}: {type(error).__name__}"
        ) from error

    if not isinstance(record, dict):
        raise NotionClientError("Output record JSON must contain an object")
    return record


def main() -> int:
    """Run a connection test or deliver one local output record."""

    parser = argparse.ArgumentParser(description="Test or use the Notion storyboard client.")
    actions = parser.add_mutually_exclusive_group(required=True)
    actions.add_argument(
        "--connection-test",
        action="store_true",
        help="Read the configured Notion data source",
    )
    actions.add_argument(
        "--schema-check",
        action="store_true",
        help="Check the configured data source against the delivery schema",
    )
    actions.add_argument(
        "--deliver",
        metavar="OUTPUT_RECORD_JSON",
        help="Deliver one local output record to Notion",
    )
    args = parser.parse_args()

    try:
        client = NotionClient()
        if args.connection_test:
            response = client.test_connection()
            print(f"Notion connection successful: {response.get('object', 'response')}")
        elif args.schema_check:
            report = client.verify_schema()
            print(json.dumps(report, indent=2, sort_keys=True))
            return 0 if report["compatible"] else 1
        else:
            record = load_output_record(args.deliver)
            response = client.create_storyboard(record)
            print("Storyboard delivery successful.")
            print(json.dumps(response, indent=2))
    except NotionClientError as error:
        print(f"Notion operation failed: {error}", file=sys.stderr)
        return 1

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
