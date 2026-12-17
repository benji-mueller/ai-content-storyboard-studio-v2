"""Tests for the Notion destination client.

The HTTP session and dotenv loader are blocked by default. Tests that need a
client install a small in-memory session and use synthetic credentials.
"""

import copy
import json
import sys
from pathlib import Path

import pytest
import requests

from src import notion_client
from src.notion_client import NotionClient, NotionClientError


PROJECT_ROOT = Path(__file__).resolve().parents[1]
OUTPUT_PATH = PROJECT_ROOT / "examples" / "output_record.json"
SYNTHETIC_API_KEY = "secret-test-notion-key"
SYNTHETIC_DATA_SOURCE_ID = "data-source-test-id"

INDEPENDENT_EXPECTED_SCHEMA = {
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


def output_record_data() -> dict:
    return json.loads(OUTPUT_PATH.read_text(encoding="utf-8"))


def response_with_json(status_code: int, payload: object) -> requests.Response:
    response = requests.Response()
    response.status_code = status_code
    response.url = "https://api.notion.com/v1/test"
    response.request = requests.Request("POST", response.url).prepare()
    response._content = json.dumps(payload).encode("utf-8")
    response.encoding = "utf-8"
    return response


def response_with_bytes(status_code: int, content: bytes) -> requests.Response:
    response = requests.Response()
    response.status_code = status_code
    response.url = "https://api.notion.com/v1/test"
    response.request = requests.Request("POST", response.url).prepare()
    response._content = content
    return response


class FakeSession:
    def __init__(self, responses: list[object] | None = None) -> None:
        self.headers: dict[str, str] = {}
        self.responses = list(responses or [])
        self.calls: list[dict] = []

    def request(self, **kwargs):
        self.calls.append(kwargs)
        if not self.responses:
            raise AssertionError("Unexpected HTTP request")
        response = self.responses.pop(0)
        if isinstance(response, BaseException):
            raise response
        return response


@pytest.fixture(autouse=True)
def block_real_http_and_dotenv(monkeypatch: pytest.MonkeyPatch) -> None:
    """Prevent accidental network access and real .env loading."""

    monkeypatch.setattr(
        notion_client.requests,
        "Session",
        lambda: pytest.fail("Unexpected real requests.Session construction"),
    )
    monkeypatch.setattr(
        notion_client,
        "load_dotenv",
        lambda *args, **kwargs: pytest.fail("Unexpected real .env loading"),
    )


@pytest.fixture
def fake_session(monkeypatch: pytest.MonkeyPatch):
    session = FakeSession()
    monkeypatch.setattr(notion_client.requests, "Session", lambda: session)
    monkeypatch.setattr(notion_client, "load_dotenv", lambda *args, **kwargs: False)
    return session


def make_client(session: FakeSession) -> NotionClient:
    client = NotionClient(
        api_key=SYNTHETIC_API_KEY,
        data_source_id=SYNTHETIC_DATA_SOURCE_ID,
        timeout=7,
    )
    assert client.session is session
    return client


@pytest.mark.parametrize(
    ("missing_key", "missing_data_source", "expected_names"),
    [
        (True, False, "NOTION_API_KEY"),
        (False, True, "NOTION_DATA_SOURCE_ID"),
        (True, True, "NOTION_API_KEY.*NOTION_DATA_SOURCE_ID"),
    ],
)
def test_missing_configuration_is_reported_without_creating_session(
    monkeypatch: pytest.MonkeyPatch,
    missing_key: bool,
    missing_data_source: bool,
    expected_names: str,
) -> None:
    monkeypatch.setattr(notion_client, "load_dotenv", lambda *args, **kwargs: False)
    if missing_key:
        monkeypatch.delenv("NOTION_API_KEY", raising=False)
    else:
        monkeypatch.setenv("NOTION_API_KEY", SYNTHETIC_API_KEY)
    if missing_data_source:
        monkeypatch.delenv("NOTION_DATA_SOURCE_ID", raising=False)
    else:
        monkeypatch.setenv("NOTION_DATA_SOURCE_ID", SYNTHETIC_DATA_SOURCE_ID)

    with pytest.raises(NotionClientError, match=expected_names):
        NotionClient()


def test_client_configures_authentication_headers_version_and_timeout(
    fake_session: FakeSession,
) -> None:
    client = make_client(fake_session)

    assert client.timeout == 7
    assert fake_session.headers == {
        "Authorization": f"Bearer {SYNTHETIC_API_KEY}",
        "Notion-Version": "2025-09-03",
        "Content-Type": "application/json",
    }


def test_default_timeout_is_used(fake_session: FakeSession) -> None:
    client = NotionClient(
        api_key=SYNTHETIC_API_KEY,
        data_source_id=SYNTHETIC_DATA_SOURCE_ID,
    )

    assert client.timeout == notion_client.REQUEST_TIMEOUT_SECONDS


@pytest.mark.parametrize(
    ("status_code", "label"),
    [(401, "401"), (403, "403"), (429, "429"), (500, "500")],
)
def test_unsuccessful_http_responses_are_safe(
    fake_session: FakeSession, status_code: int, label: str
) -> None:
    fake_session.responses.append(
        response_with_json(
            status_code,
            {"message": "private response body", "token": SYNTHETIC_API_KEY},
        )
    )
    client = make_client(fake_session)

    with pytest.raises(NotionClientError) as error:
        client.test_connection()

    message = str(error.value)
    assert f"HTTP {label}" in message
    assert SYNTHETIC_API_KEY not in message
    assert "private response body" not in message
    assert "Authorization" not in message


@pytest.mark.parametrize(
    ("exception", "message"),
    [
        (requests.ConnectionError("private connection detail"), "Could not connect"),
        (requests.Timeout("private timeout detail"), "timed out"),
        (requests.RequestException("private request detail"), "request failed"),
    ],
)
def test_http_exceptions_are_converted_to_safe_errors(
    fake_session: FakeSession, exception: Exception, message: str
) -> None:
    fake_session.responses.append(exception)
    client = make_client(fake_session)

    with pytest.raises(NotionClientError, match=message) as error:
        client.test_connection()

    assert "private" not in str(error.value)


def test_invalid_json_response_is_rejected(fake_session: FakeSession) -> None:
    fake_session.responses.append(response_with_bytes(200, b"not valid json"))
    client = make_client(fake_session)

    with pytest.raises(NotionClientError, match="invalid JSON"):
        client.test_connection()


@pytest.mark.parametrize("payload", [[], "text", 7, None])
def test_unexpected_top_level_response_structure_is_rejected(
    fake_session: FakeSession, payload: object
) -> None:
    fake_session.responses.append(response_with_json(200, payload))
    client = make_client(fake_session)

    with pytest.raises(NotionClientError, match="unexpected response format"):
        client.test_connection()


def test_connection_success_uses_get_endpoint_and_timeout(fake_session: FakeSession) -> None:
    fake_session.responses.append(response_with_json(200, {"object": "data_source"}))
    client = make_client(fake_session)

    result = client.test_connection()

    assert result == {"object": "data_source"}
    assert fake_session.calls == [
        {
            "method": "GET",
            "url": "https://api.notion.com/v1/data_sources/data-source-test-id",
            "json": None,
            "timeout": 7,
        }
    ]


def compatible_schema() -> dict:
    properties = {}
    for name, property_type in INDEPENDENT_EXPECTED_SCHEMA.items():
        property_data = {"id": f"private-{name}", "type": property_type, property_type: {}}
        if name == "Content Format":
            property_data["select"] = {"options": [{"name": "video_tutorial"}]}
        elif name == "Status":
            property_data["select"] = {"options": [{"name": "draft"}]}
        properties[name] = property_data
    return {"object": "data_source", "id": "private-data-source-id", "properties": properties}


def test_independent_expected_schema_matches_delivery_mapping() -> None:
    assert INDEPENDENT_EXPECTED_SCHEMA == notion_client.EXPECTED_DATA_SOURCE_PROPERTIES
    mapped_properties = NotionClient._build_properties(output_record_data())
    assert set(mapped_properties) == set(INDEPENDENT_EXPECTED_SCHEMA)
    assert {
        name: next(iter(value))
        for name, value in mapped_properties.items()
        if name in {"Title", "Content Format", "Language", "Duration (seconds)", "Status", "Created At"}
    } == {
        "Title": "title",
        "Content Format": "select",
        "Language": "select",
        "Duration (seconds)": "number",
        "Status": "select",
        "Created At": "date",
    }


def test_schema_check_accepts_compatible_properties_and_required_options(
    fake_session: FakeSession,
) -> None:
    fake_session.responses.append(response_with_json(200, compatible_schema()))
    client = make_client(fake_session)

    report = client.verify_schema()

    assert report["compatible"] is True
    assert set(report["matching_properties"]) == set(INDEPENDENT_EXPECTED_SCHEMA)
    assert report["missing_properties"] == []
    assert report["incorrect_property_types"] == {}
    assert report["missing_required_options"] == {}
    assert report["additional_property_count"] == 0
    assert len(fake_session.calls) == 1
    assert fake_session.calls[0]["method"] == "GET"
    assert fake_session.calls[0]["url"].endswith(
        "/data_sources/data-source-test-id"
    )


@pytest.mark.parametrize(
    ("mutation", "category", "property_name"),
    [
        (lambda schema: schema["properties"].pop("Status"), "missing", "Status"),
        (
            lambda schema: schema["properties"].update(
                {"Duration (sec)": schema["properties"].pop("Duration (seconds)")}
            ),
            "missing",
            "Duration (seconds)",
        ),
        (
            lambda schema: schema["properties"]["Language"].update({"type": "rich_text"}),
            "incorrect_property_types",
            "Language",
        ),
        (
            lambda schema: schema["properties"]["Content Format"]["select"].update(
                {"options": [{"name": "other"}]}
            ),
            "missing_required_options",
            "Content Format",
        ),
        (
            lambda schema: schema["properties"]["Status"]["select"].update(
                {"options": [{"name": "approved"}]}
            ),
            "missing_required_options",
            "Status",
        ),
    ],
)
def test_schema_check_reports_incompatibility_details(
    fake_session: FakeSession, mutation, category: str, property_name: str
) -> None:
    schema = compatible_schema()
    mutation(schema)
    fake_session.responses.append(response_with_json(200, schema))
    client = make_client(fake_session)

    report = client.verify_schema()

    assert report["compatible"] is False
    if category == "missing":
        assert report["missing_properties"] == [property_name]
    elif category == "incorrect_property_types":
        assert set(report[category]) == {property_name}
        assert report[category][property_name] == {
            "expected": "select",
            "actual": "rich_text",
        }
    else:
        assert report[category] == {property_name: [
            "video_tutorial" if property_name == "Content Format" else "draft"
        ]}


def test_schema_check_ignores_additional_properties(fake_session: FakeSession) -> None:
    schema = compatible_schema()
    schema["properties"]["Notes"] = {
        "id": "private-extra-id",
        "type": "rich_text",
        "rich_text": {},
    }
    fake_session.responses.append(response_with_json(200, schema))
    client = make_client(fake_session)

    report = client.verify_schema()

    assert report["compatible"] is True
    assert report["additional_property_count"] == 1
    assert "Notes" not in json.dumps(report)


@pytest.mark.parametrize(
    "payload",
    [{}, {"properties": []}, {"properties": {"Title": "not an object"}}],
)
def test_schema_check_reports_malformed_schema_response(
    fake_session: FakeSession, payload: dict
) -> None:
    fake_session.responses.append(response_with_json(200, payload))
    client = make_client(fake_session)

    report = client.verify_schema()

    assert report["compatible"] is False
    assert (
        "error" in report
        or report.get("malformed_properties")
        or report["missing_properties"]
    )


def test_schema_check_api_failure_is_safe(fake_session: FakeSession) -> None:
    fake_session.responses.append(
        response_with_json(
            403,
            {
                "id": "private-id",
                "url": "https://app.notion.com/private",
                "token": SYNTHETIC_API_KEY,
            },
        )
    )
    client = make_client(fake_session)

    with pytest.raises(NotionClientError) as error:
        client.verify_schema()

    message = str(error.value)
    assert "HTTP 403" in message
    assert "data-source-test-id" not in message
    assert SYNTHETIC_API_KEY not in message
    assert "private-id" not in message
    assert "app.notion.com" not in message


def test_schema_report_redacts_untrusted_names_and_types(
    fake_session: FakeSession,
) -> None:
    schema = compatible_schema()
    schema["properties"]["synthetic-private-property-sk-123"] = {
        "id": "private-property-id",
        "type": "synthetic-private-type",
    }
    schema["properties"]["Language"]["type"] = "synthetic-private-type"
    fake_session.responses.append(response_with_json(200, schema))
    client = make_client(fake_session)

    report = client.verify_schema()

    serialized = json.dumps(report)
    assert report["additional_property_count"] == 1
    assert report["incorrect_property_types"]["Language"]["actual"] == "<unexpected-type>"
    assert "synthetic-private-property-sk-123" not in serialized
    assert "synthetic-private-type" not in serialized
    assert "private-property-id" not in serialized


class FakeSchemaCliClient:
    report = {"compatible": True, "matching_properties": []}

    def __init__(self) -> None:
        pass

    def verify_schema(self) -> dict:
        return self.report


class FailingSchemaCliClient:
    def __init__(self) -> None:
        pass

    def verify_schema(self) -> dict:
        raise NotionClientError("Notion returned HTTP 503 for GET request")


@pytest.mark.parametrize(("compatible", "expected_exit"), [(True, 0), (False, 1)])
def test_schema_check_cli_exit_code(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    compatible: bool,
    expected_exit: int,
) -> None:
    FakeSchemaCliClient.report = {"compatible": compatible}
    monkeypatch.setattr(notion_client, "NotionClient", FakeSchemaCliClient)
    monkeypatch.setattr(sys, "argv", ["notion_client.py", "--schema-check"])

    assert notion_client.main() == expected_exit
    output = capsys.readouterr()
    assert output.err == ""
    assert json.loads(output.out)["compatible"] is compatible


def test_schema_check_cli_retrieval_failure_is_safe(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    monkeypatch.setattr(notion_client, "NotionClient", FailingSchemaCliClient)
    monkeypatch.setattr(sys, "argv", ["notion_client.py", "--schema-check"])

    assert notion_client.main() == 1
    output = capsys.readouterr()
    assert "HTTP 503" in output.err
    assert "GET request" in output.err
    assert "/data_sources/" not in output.err
    assert output.out == ""


def test_project_exists_queries_exact_project_filter_and_detects_existing(
    fake_session: FakeSession,
) -> None:
    fake_session.responses.append(response_with_json(200, {"results": [{"id": "page-1"}]}))
    client = make_client(fake_session)

    assert client.project_exists("PROJECT-001") is True
    call = fake_session.calls[0]
    assert call["method"] == "POST"
    assert call["url"].endswith("/data_sources/data-source-test-id/query")
    assert call["timeout"] == 7
    assert call["json"] == {
        "filter": {
            "property": "Project ID",
            "rich_text": {"equals": "PROJECT-001"},
        },
        "page_size": 1,
    }


def test_project_exists_returns_false_for_empty_results(fake_session: FakeSession) -> None:
    fake_session.responses.append(response_with_json(200, {"results": []}))
    client = make_client(fake_session)

    assert client.project_exists("PROJECT-NEW") is False


@pytest.mark.parametrize(
    "payload",
    [{}, {"results": "not a list"}, {"results": ["not an object"]}],
)
def test_malformed_duplicate_query_response_is_rejected(
    fake_session: FakeSession, payload: dict
) -> None:
    fake_session.responses.append(response_with_json(200, payload))
    client = make_client(fake_session)

    with pytest.raises(NotionClientError, match="duplicate query"):
        client.project_exists("PROJECT-001")


@pytest.mark.parametrize(
    "payload", [{}, {"results": "not a list"}, {"results": ["not an object"]}]
)
def test_malformed_duplicate_query_prevents_page_creation(
    fake_session: FakeSession, payload: dict
) -> None:
    fake_session.responses.append(response_with_json(200, payload))
    client = make_client(fake_session)

    with pytest.raises(NotionClientError, match="duplicate query"):
        client.create_storyboard(output_record_data())

    assert len(fake_session.calls) == 1


def rich_text_value(property_data: dict) -> str:
    return "".join(item["text"]["content"] for item in property_data["rich_text"])


def paragraph_text(block: dict) -> str:
    return "".join(
        item["text"]["content"] for item in block[block["type"]]["rich_text"]
    )


def page_response() -> requests.Response:
    return response_with_json(200, {"object": "page", "id": "page-created-id"})


def deliverable_session(fake_session: FakeSession) -> None:
    fake_session.responses.extend(
        [response_with_json(200, {"results": []}), page_response()]
    )


def test_duplicate_rejection_happens_before_page_creation(
    fake_session: FakeSession,
) -> None:
    fake_session.responses.append(response_with_json(200, {"results": [{"id": "existing"}]}))
    client = make_client(fake_session)

    with pytest.raises(NotionClientError, match="Duplicate assignment rejected"):
        client.create_storyboard(output_record_data())

    assert len(fake_session.calls) == 1
    assert fake_session.calls[0]["url"].endswith("/query")


def test_query_failure_prevents_page_creation(fake_session: FakeSession) -> None:
    fake_session.responses.append(requests.ConnectionError("query failed"))
    client = make_client(fake_session)

    with pytest.raises(NotionClientError, match="Could not connect"):
        client.create_storyboard(output_record_data())

    assert len(fake_session.calls) == 1


def test_storyboard_delivery_maps_all_properties_and_parent(
    fake_session: FakeSession,
) -> None:
    deliverable_session(fake_session)
    client = make_client(fake_session)
    record = output_record_data()

    result = client.create_storyboard(record)

    assert result["object"] == "page"
    page_call = fake_session.calls[1]
    payload = page_call["json"]
    assert page_call["method"] == "POST"
    assert page_call["url"] == "https://api.notion.com/v1/pages"
    assert page_call["timeout"] == 7
    assert payload["parent"] == {"data_source_id": SYNTHETIC_DATA_SOURCE_ID}
    properties = payload["properties"]
    assert set(properties) == {
        "Title",
        "Project ID",
        "Source ID",
        "Source Title",
        "Source Reference",
        "Source Pages",
        "Target Audience",
        "Learning Objective",
        "Content Format",
        "Language",
        "Duration (seconds)",
        "Status",
        "Created At",
    }
    assert properties["Title"]["title"][0]["text"]["content"] == record["title"]
    assert rich_text_value(properties["Project ID"]) == record["project_id"]
    assert rich_text_value(properties["Source ID"]) == record["source_id"]
    assert rich_text_value(properties["Source Title"]) == record["source_title"]
    assert rich_text_value(properties["Source Reference"]) == record["source_reference"]
    assert rich_text_value(properties["Source Pages"]) == record["source_pages"]
    assert rich_text_value(properties["Target Audience"]) == record["target_audience"]
    assert rich_text_value(properties["Learning Objective"]) == record["learning_objective"]
    assert properties["Content Format"] == {"select": {"name": "video_tutorial"}}
    assert properties["Language"] == {"select": {"name": "English"}}
    assert properties["Duration (seconds)"] == {"number": 60}
    assert properties["Status"] == {"select": {"name": "draft"}}
    assert properties["Created At"] == {"date": {"start": record["created_at"]}}


def test_property_mapping_uses_alternative_language_duration_and_scene_values(
    fake_session: FakeSession,
) -> None:
    record = output_record_data()
    record["language"] = "Deutsch"
    record["duration_seconds"] = 120
    durations = [16, 24, 30, 30, 20]
    for scene, duration in zip(record["scenes"], durations):
        scene["duration_seconds"] = duration
    deliverable_session(fake_session)
    client = make_client(fake_session)

    client.create_storyboard(record)

    properties = fake_session.calls[1]["json"]["properties"]
    assert properties["Language"] == {"select": {"name": "Deutsch"}}
    assert properties["Duration (seconds)"] == {"number": 120}
    scene_text = "\n".join(
        paragraph_text(block)
        for block in fake_session.calls[1]["json"]["children"]
        if block["type"] == "paragraph"
    )
    for scene, duration in zip(record["scenes"], durations):
        assert f"Scene {scene['scene_number']}: {scene['scene_title']} ({duration} seconds)" in scene_text


def test_storyboard_content_preserves_order_quotes_warnings_and_review_notice(
    fake_session: FakeSession,
) -> None:
    record = output_record_data()
    record["warnings"] = ["Narration timing requires human review."]
    deliverable_session(fake_session)
    client = make_client(fake_session)

    client.create_storyboard(record)

    children = fake_session.calls[1]["json"]["children"]
    text = "\n".join(paragraph_text(block) for block in children)
    positions = [text.index(f"Scene {number}:") for number in range(1, 6)]
    assert positions == sorted(positions)
    for scene in record["scenes"]:
        source_quote = scene["source_quote"] or "[No source quote supplied]"
        assert f"Scene {scene['scene_number']}: {scene['scene_title']} ({scene['duration_seconds']} seconds)" in text
        assert f"Shot type: {scene['shot_type']}" in text
        assert f"Visual direction: {scene['visual_direction']}" in text
        assert f"Narration: {scene['narration']}" in text
        assert f"On-screen text: {scene['on_screen_text']}" in text
        assert f"Source quote: {source_quote}" in text
    assert "Warning: Narration timing requires human review." in text
    assert "Human review required before publication." in text


def test_no_warnings_are_represented_as_none(fake_session: FakeSession) -> None:
    deliverable_session(fake_session)
    client = make_client(fake_session)

    client.create_storyboard(output_record_data())

    text = "\n".join(
        paragraph_text(block)
        for block in fake_session.calls[1]["json"]["children"]
    )
    assert "Warnings" in text
    assert "None" in text
    assert "Warning:" not in text


def test_optional_source_pages_are_represented_as_empty_rich_text(
    fake_session: FakeSession,
) -> None:
    record = output_record_data()
    record["source_pages"] = None
    deliverable_session(fake_session)
    client = make_client(fake_session)

    client.create_storyboard(record)

    properties = fake_session.calls[1]["json"]["properties"]
    assert properties["Source Pages"] == {"rich_text": []}


def test_long_scene_text_is_split_into_notion_sized_chunks(
    fake_session: FakeSession,
) -> None:
    record = output_record_data()
    long_narration = "N" * 4501
    record["scenes"][0]["narration"] = long_narration
    deliverable_session(fake_session)
    client = make_client(fake_session)

    client.create_storyboard(record)

    children = fake_session.calls[1]["json"]["children"]
    scene_block = next(
        block
        for block in children
        if block["type"] == "paragraph" and "Scene 1:" in paragraph_text(block)
    )
    chunks = scene_block["paragraph"]["rich_text"]
    assert len(chunks) > 1
    assert all(len(item["text"]["content"]) <= 2000 for item in chunks)
    assert long_narration in "".join(item["text"]["content"] for item in chunks)


@pytest.mark.parametrize("length", [1999, 2000, 2001, 4501])
def test_title_and_rich_text_properties_chunk_and_reconstruct_exactly(length: int) -> None:
    record = output_record_data()
    title = "T" * length
    reference = "R" * length
    record["title"] = title
    record["source_reference"] = reference

    properties = NotionClient._build_properties(record)
    title_chunks = properties["Title"]["title"]
    reference_chunks = properties["Source Reference"]["rich_text"]

    assert all(len(item["text"]["content"]) <= 2000 for item in title_chunks)
    assert all(len(item["text"]["content"]) <= 2000 for item in reference_chunks)
    assert "".join(item["text"]["content"] for item in title_chunks) == title
    assert "".join(item["text"]["content"] for item in reference_chunks) == reference


@pytest.mark.parametrize(
    "change",
    [
        {"status": "approved"},
        {"duration_seconds": "60"},
        {"scenes": []},
    ],
)
def test_invalid_output_record_is_rejected_before_any_http_call(
    fake_session: FakeSession, change: dict
) -> None:
    record = output_record_data()
    record.update(change)
    client = make_client(fake_session)

    with pytest.raises(NotionClientError, match="Output record validation failed"):
        client.create_storyboard(record)

    assert fake_session.calls == []


def test_same_source_id_can_be_delivered_for_a_different_project(
    fake_session: FakeSession,
) -> None:
    record = output_record_data()
    record["project_id"] = "PROJECT-OTHER"
    deliverable_session(fake_session)
    client = make_client(fake_session)

    client.create_storyboard(record)

    query_call = fake_session.calls[0]
    assert query_call["json"]["filter"]["rich_text"]["equals"] == "PROJECT-OTHER"
    assert record["source_id"] == "SONY-001"
    assert len(fake_session.calls) == 2


def test_page_creation_timeout_is_not_retried(fake_session: FakeSession) -> None:
    fake_session.responses.extend(
        [response_with_json(200, {"results": []}), requests.Timeout("page timeout")]
    )
    client = make_client(fake_session)

    with pytest.raises(NotionClientError, match="timed out"):
        client.create_storyboard(output_record_data())

    assert len(fake_session.calls) == 2
    assert fake_session.calls[1]["url"].endswith("/pages")


@pytest.mark.parametrize(
    "payload",
    [
        {"object": "database", "id": "page-created-id"},
        {"object": "page"},
        {"object": "page", "id": ""},
        {"object": "page", "id": 123},
    ],
)
def test_successful_http_without_valid_page_confirmation_is_unconfirmed(
    fake_session: FakeSession, payload: dict
) -> None:
    fake_session.responses.extend(
        [response_with_json(200, {"results": []}), response_with_json(200, payload)]
    )
    client = make_client(fake_session)

    with pytest.raises(NotionClientError, match="page creation was not confirmed"):
        client.create_storyboard(output_record_data())

    assert len(fake_session.calls) == 2
    assert fake_session.calls[1]["url"].endswith("/pages")


def test_valid_page_confirmation_is_returned_unchanged(fake_session: FakeSession) -> None:
    confirmation = {"object": "page", "id": "page-created-id", "url": "private"}
    fake_session.responses.extend(
        [response_with_json(200, {"results": []}), response_with_json(200, confirmation)]
    )
    client = make_client(fake_session)

    result = client.create_storyboard(output_record_data())

    assert result == confirmation


class FakeCliClient:
    last_instance: "FakeCliClient | None" = None

    def __init__(self, response: dict | None = None) -> None:
        self.response = response or {"object": "data_source"}
        self.created: list[dict] = []
        self.__class__.last_instance = self

    def test_connection(self) -> dict:
        return self.response

    def create_storyboard(self, record: dict) -> dict:
        self.created.append(record)
        return {"object": "page", "id": "page-created-id"}


def test_connection_cli_success_and_failure(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setattr(notion_client, "NotionClient", FakeCliClient)
    monkeypatch.setattr(sys, "argv", ["notion_client.py", "--connection-test"])

    assert notion_client.main() == 0
    assert "connection successful" in capsys.readouterr().out

    class FailingCliClient:
        def __init__(self) -> None:
            pass

        def test_connection(self) -> dict:
            raise NotionClientError("safe connection failure")

    monkeypatch.setattr(notion_client, "NotionClient", FailingCliClient)
    assert notion_client.main() == 1
    assert "safe connection failure" in capsys.readouterr().err


def test_delivery_cli_loads_record_and_reports_success(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    fake_client = FakeCliClient()
    monkeypatch.setattr(notion_client, "NotionClient", lambda: fake_client)
    monkeypatch.setattr(
        sys, "argv", ["notion_client.py", "--deliver", str(OUTPUT_PATH)]
    )

    assert notion_client.main() == 0
    assert fake_client.created == [output_record_data()]
    assert "delivery successful" in capsys.readouterr().out


@pytest.mark.parametrize("file_kind", ["missing", "malformed", "list"])
def test_delivery_cli_reports_local_file_errors(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    file_kind: str,
) -> None:
    if file_kind == "missing":
        path = tmp_path / "missing.json"
    else:
        path = tmp_path / f"{file_kind}.json"
        if file_kind == "malformed":
            path.write_text('{"project_id": ', encoding="utf-8")
        else:
            path.write_text("[]", encoding="utf-8")

    monkeypatch.setattr(notion_client, "NotionClient", FakeCliClient)
    monkeypatch.setattr(sys, "argv", ["notion_client.py", "--deliver", str(path)])

    assert notion_client.main() == 1
    error_output = capsys.readouterr().err
    if file_kind == "missing":
        assert "Output record file not found" in error_output
    elif file_kind == "malformed":
        assert "Malformed JSON" in error_output
    elif file_kind == "list":
        assert "must contain an object" in error_output
    assert FakeCliClient.last_instance is not None
    assert FakeCliClient.last_instance.created == []


def test_invalid_utf8_output_record_has_clear_cli_error(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    path = tmp_path / "invalid_utf8.json"
    path.write_bytes(b'{"project_id": "\xff"}')
    monkeypatch.setattr(notion_client, "NotionClient", FakeCliClient)
    monkeypatch.setattr(sys, "argv", ["notion_client.py", "--deliver", str(path)])

    assert notion_client.main() == 1
    assert "not valid UTF-8" in capsys.readouterr().err


def test_create_storyboard_does_not_mutate_input_record(fake_session: FakeSession) -> None:
    record = output_record_data()
    before = copy.deepcopy(record)
    deliverable_session(fake_session)
    client = make_client(fake_session)

    client.create_storyboard(record)

    assert record == before
