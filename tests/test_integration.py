"""Isolated orchestration tests for the end-to-end workflow."""

import copy
import json
from pathlib import Path
from types import SimpleNamespace

import httpx2
import pytest
from openai import APIResponseValidationError
from pydantic import ValidationError

from src import integration
from src.evidence import EvidenceWriteError, EvidenceWriter
from src.input_validation import load_input_file
from src import llm_transform
from src.notion_client import NotionClientError
from src.output_validation import OutputValidationError, StoryboardResponse


PROJECT_ROOT = Path(__file__).resolve().parents[1]
INPUT_PATH = PROJECT_ROOT / "examples" / "input_valid.json"
RESPONSE_PATH = PROJECT_ROOT / "examples" / "llm_response.json"


def valid_input():
    return load_input_file(INPUT_PATH)


def response_data() -> dict:
    return json.loads(RESPONSE_PATH.read_text(encoding="utf-8"))


def valid_response() -> StoryboardResponse:
    return StoryboardResponse.model_validate(response_data())


def run_directory(root: Path) -> Path:
    directories = [path for path in root.iterdir() if path.is_dir()]
    assert len(directories) == 1
    return directories[0]


def read_evidence(root: Path, filename: str) -> object:
    return json.loads((run_directory(root) / filename).read_text(encoding="utf-8"))


class FakeNotionClient:
    def __init__(
        self,
        events: list[str],
        *,
        project_exists_result: bool = False,
        project_exists_error: Exception | None = None,
        delivery_result: object | None = None,
        delivery_error: Exception | None = None,
    ) -> None:
        self.events = events
        self.project_exists_result = project_exists_result
        self.project_exists_error = project_exists_error
        self.delivery_result = delivery_result if delivery_result is not None else {
            "object": "page",
            "id": "private-page-id",
            "url": "https://app.notion.com/private-page",
        }
        self.delivery_error = delivery_error
        self.project_queries: list[str] = []
        self.created_records: list[dict] = []

    def project_exists(self, project_id: str) -> bool:
        self.events.append("notion.project_exists")
        self.project_queries.append(project_id)
        if self.project_exists_error:
            raise self.project_exists_error
        return self.project_exists_result

    def create_storyboard(self, record: dict) -> object:
        self.events.append("notion.create_storyboard")
        self.created_records.append(record)
        if self.delivery_error:
            raise self.delivery_error
        return self.delivery_result


def callback_generator(
    events: list[str],
    *,
    response: object | None = None,
    request_error: Exception | None = None,
    response_error: Exception | None = None,
) -> callable:
    storyboard = response or valid_response()

    def generate(
        input_data,
        *,
        on_request=None,
        on_response=None,
        on_state=None,
        on_metrics=None,
    ):
        events.append("llm.start")
        if on_state:
            on_state("request_prepared")
        if on_request:
            if request_error:
                raise request_error
            on_request(
                {
                    "model": "gpt-test-requested",
                    "messages": [{"role": "system", "content": "test"}],
                    "response_format": {"name": "StoryboardResponse"},
                }
            )
        events.append("llm.request_saved")
        if on_state:
            on_state("api_call_attempted")
        events.append("llm.api_call")
        if on_state:
            on_state("response_received")
        if on_metrics:
            on_metrics(
                {
                    "requested_model": "gpt-test-requested",
                    "actual_returned_model": "gpt-test-returned",
                    "input_tokens": 0,
                    "output_tokens": 12,
                    "total_tokens": 12,
                    "openai_call_duration_seconds": 0.25,
                }
            )
        if on_response:
            if response_error:
                raise response_error
            on_response(
                {
                    "available": True,
                    "model": "gpt-test-returned",
                    "content": storyboard.model_dump_json()
                    if isinstance(storyboard, StoryboardResponse)
                    else None,
                }
            )
        events.append("llm.return")
        return storyboard

    return generate


class RawLLMResponse:
    def __init__(self, data: dict) -> None:
        self.data = data

    def model_dump(self) -> dict:
        return self.data


class FakeSDKCompletions:
    def __init__(self, result: object) -> None:
        self.result = result
        self.calls: list[dict] = []

    def parse(self, **kwargs):
        self.calls.append(kwargs)
        if isinstance(self.result, BaseException):
            raise self.result
        return self.result


class FakeOpenAI:
    instances: list["FakeOpenAI"] = []
    next_result: object = None

    def __init__(self, **kwargs) -> None:
        self.init_kwargs = kwargs
        self.chat = SimpleNamespace(
            completions=FakeSDKCompletions(self.__class__.next_result)
        )
        self.__class__.instances.append(self)


def sdk_completion(
    response: StoryboardResponse | None = None,
    *,
    content: str | None = None,
    usage: object | None = None,
    model: str = "gpt-test-returned",
) -> SimpleNamespace:
    message = SimpleNamespace(
        content=content if content is not None else response.model_dump_json(),
        parsed=response,
        refusal=None,
    )
    choice = SimpleNamespace(message=message, finish_reason="stop")
    return SimpleNamespace(model=model, usage=usage, choices=[choice])


def configure_real_transformer(
    monkeypatch: pytest.MonkeyPatch, result: object
) -> type[FakeOpenAI]:
    FakeOpenAI.instances = []
    FakeOpenAI.next_result = result
    monkeypatch.setattr(llm_transform, "OpenAI", FakeOpenAI)
    monkeypatch.setattr(llm_transform, "load_dotenv", lambda **kwargs: False)
    monkeypatch.setenv("OPENAI_API_KEY", "synthetic-openai-key")
    monkeypatch.setenv("OPENAI_MODEL", "gpt-test-requested")
    return FakeOpenAI


def install_callback_generator(monkeypatch: pytest.MonkeyPatch, generator: callable) -> callable:
    monkeypatch.setattr(integration, "generate_storyboard", generator)
    return integration.generate_storyboard


def test_successful_workflow_orders_stages_and_writes_complete_evidence(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    events: list[str] = []
    notion = FakeNotionClient(events)
    generator = callback_generator(events)
    selected_generator = install_callback_generator(monkeypatch, generator)

    result = integration.run_integration(
        INPUT_PATH,
        notion_client_factory=lambda: notion,
        storyboard_generator=selected_generator,
        progress=events.append,
        evidence_root=tmp_path,
    )

    assert result["object"] == "page"
    assert events.index("Stage 1/6: loading and validating input") < events.index(
        "Stage 3/6: checking project_id 'PROJECT-001' for duplicates"
    )
    assert events.index("notion.project_exists") < events.index("llm.api_call")
    assert events.index("llm.return") < events.index("notion.create_storyboard")
    assert notion.project_queries == ["PROJECT-001"]
    assert len(notion.created_records) == 1
    assert events.count("llm.api_call") == 1
    assert notion.created_records[0]["learning_objective"] == valid_input().creative_brief.learning_objective

    run_dir = run_directory(tmp_path)
    expected_files = {
        "01_input.json",
        "02_llm_request.json",
        "03_llm_response.json",
        "04_output_record.json",
        "05_notion_response.json",
        "06_run_summary.json",
    }
    assert {path.name for path in run_dir.iterdir()} == expected_files
    request_evidence = read_evidence(tmp_path, "02_llm_request.json")
    assert request_evidence["model"] == "gpt-test-requested"
    assert [message["role"] for message in request_evidence["messages"]] == ["system"]
    assert request_evidence["messages"][0]["content"] == "test"
    response_evidence = read_evidence(tmp_path, "03_llm_response.json")
    assert response_evidence["available"] is True
    assert "Your first photograph" in response_evidence["content"]
    assert read_evidence(tmp_path, "01_input.json")["creative_brief"]["project_id"] == "PROJECT-001"
    assert read_evidence(tmp_path, "04_output_record.json")["learning_objective"] == valid_input().creative_brief.learning_objective
    assert read_evidence(tmp_path, "05_notion_response.json")["id"] == "<REDACTED_NOTION_IDENTIFIER>"
    summary = read_evidence(tmp_path, "06_run_summary.json")
    assert summary["status"] == "success"
    assert summary["last_completed_stage"] == "notion_delivery"
    assert summary["request_state"] == "response_received"
    assert summary["metrics"]["requested_model"] == "gpt-test-requested"
    assert summary["metrics"]["actual_returned_model"] == "gpt-test-returned"
    assert summary["metrics"]["input_tokens"] == 0
    assert summary["metrics"]["output_tokens"] == 12
    assert summary["metrics"]["total_workflow_duration_seconds"] is not None


def test_default_generator_identity_receives_callbacks(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    events: list[str] = []
    generator = callback_generator(events)
    selected_generator = install_callback_generator(monkeypatch, generator)
    notion = FakeNotionClient(events)

    integration.run_integration(
        INPUT_PATH,
        notion_client_factory=lambda: notion,
        storyboard_generator=selected_generator,
        evidence_root=tmp_path,
        progress=lambda message: None,
    )

    assert "llm.request_saved" in events
    assert (run_directory(tmp_path) / "02_llm_request.json").exists()


def test_real_transformer_success_uses_sdk_once_and_preserves_evidence(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    response = valid_response()
    sdk = configure_real_transformer(
        monkeypatch,
        sdk_completion(response, usage=None),
    )
    events: list[str] = []
    notion = FakeNotionClient(events)

    integration.run_integration(
        INPUT_PATH,
        notion_client_factory=lambda: notion,
        storyboard_generator=integration.generate_storyboard,
        evidence_root=tmp_path,
        progress=events.append,
    )

    assert len(sdk.instances) == 1
    assert len(sdk.instances[0].chat.completions.calls) == 1
    request = read_evidence(tmp_path, "02_llm_request.json")
    assert request["model"] == "gpt-test-requested"
    assert request["response_format"]["name"] == "StoryboardResponse"
    response_evidence = read_evidence(tmp_path, "03_llm_response.json")
    assert response_evidence["content"] == response.model_dump_json()
    summary = read_evidence(tmp_path, "06_run_summary.json")
    assert summary["metrics"]["actual_returned_model"] == "gpt-test-returned"
    assert summary["metrics"]["input_tokens"] is None
    assert summary["metrics"]["output_tokens"] is None
    assert summary["metrics"]["total_tokens"] is None
    assert len(notion.created_records) == 1


def test_real_transformer_invalid_json_is_distinct_from_missing_fields(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    http_response = httpx2.Response(
        200,
        request=httpx2.Request("POST", "https://api.openai.com"),
        content=b"{invalid json",
    )
    sdk = configure_real_transformer(
        monkeypatch,
        APIResponseValidationError(http_response, {"choices": []}),
    )
    notion = FakeNotionClient([])

    with pytest.raises(integration.IntegrationError, match="could not be parsed"):
        integration.run_integration(
            INPUT_PATH,
            notion_client_factory=lambda: notion,
            storyboard_generator=integration.generate_storyboard,
            evidence_root=tmp_path,
            progress=lambda message: None,
        )

    assert len(sdk.instances[0].chat.completions.calls) == 1
    assert notion.created_records == []
    assert read_evidence(tmp_path, "02_llm_request.json")["model"] == "gpt-test-requested"
    fallback = read_evidence(tmp_path, "03_llm_response.json")
    assert fallback["available"] is False
    assert not (run_directory(tmp_path) / "04_output_record.json").exists()


def test_real_transformer_missing_required_fields_is_rejected(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    with pytest.raises(ValidationError) as validation_error:
        StoryboardResponse.model_validate_json('{"status": "success"}')
    sdk = configure_real_transformer(monkeypatch, validation_error.value)
    notion = FakeNotionClient([])

    with pytest.raises(integration.IntegrationError, match="could not be parsed"):
        integration.run_integration(
            INPUT_PATH,
            notion_client_factory=lambda: notion,
            storyboard_generator=integration.generate_storyboard,
            evidence_root=tmp_path,
            progress=lambda message: None,
        )

    assert len(sdk.instances[0].chat.completions.calls) == 1
    assert notion.created_records == []
    assert read_evidence(tmp_path, "03_llm_response.json")["available"] is False


def test_real_transformer_request_evidence_failure_prevents_sdk_call(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    sdk = configure_real_transformer(monkeypatch, sdk_completion(valid_response()))
    original_write_json = EvidenceWriter.write_json

    def fail_request_evidence(self, filename, value):
        if filename == "02_llm_request.json":
            raise EvidenceWriteError("request evidence sink failed")
        return original_write_json(self, filename, value)

    monkeypatch.setattr(EvidenceWriter, "write_json", fail_request_evidence)
    notion = FakeNotionClient([])

    with pytest.raises(integration.IntegrationError, match="Evidence writing failed"):
        integration.run_integration(
            INPUT_PATH,
            notion_client_factory=lambda: notion,
            storyboard_generator=integration.generate_storyboard,
            evidence_root=tmp_path,
            progress=lambda message: None,
        )

    assert sdk.instances == []
    assert notion.created_records == []
    assert not (run_directory(tmp_path) / "02_llm_request.json").exists()
    assert read_evidence(tmp_path, "03_llm_response.json")["available"] is False


def test_real_transformer_preserves_response_before_contextual_rejection(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    data = response_data()
    data["scenes"][1]["source_quote"] = "Not an exact source quote"
    rejected = StoryboardResponse.model_validate(data)
    sdk = configure_real_transformer(monkeypatch, sdk_completion(rejected))
    notion = FakeNotionClient([])

    with pytest.raises(integration.IntegrationError, match="Contextual storyboard validation failed"):
        integration.run_integration(
            INPUT_PATH,
            notion_client_factory=lambda: notion,
            storyboard_generator=integration.generate_storyboard,
            evidence_root=tmp_path,
            progress=lambda message: None,
        )

    assert len(sdk.instances[0].chat.completions.calls) == 1
    saved_response = read_evidence(tmp_path, "03_llm_response.json")
    assert rejected.model_dump_json() == saved_response["content"]
    assert "Not an exact source quote" in saved_response["content"]
    assert notion.created_records == []
    assert not (run_directory(tmp_path) / "04_output_record.json").exists()


def test_duplicate_project_stops_before_llm_and_page_creation(tmp_path: Path) -> None:
    events: list[str] = []
    notion = FakeNotionClient(events, project_exists_result=True)
    llm_calls: list[str] = []

    def should_not_run(input_data):
        llm_calls.append("called")
        raise AssertionError("LLM should not run for a duplicate")

    with pytest.raises(integration.IntegrationError, match="Duplicate assignment rejected"):
        integration.run_integration(
            INPUT_PATH,
            notion_client_factory=lambda: notion,
            storyboard_generator=should_not_run,
            evidence_root=tmp_path,
            progress=lambda message: None,
        )

    assert llm_calls == []
    assert notion.created_records == []
    summary = read_evidence(tmp_path, "06_run_summary.json")
    assert summary["last_completed_stage"] == "input_validation"
    assert summary["request_state"] == "request_not_prepared"
    assert summary["metrics"]["notion_duplicate_check_duration_seconds"] is not None


@pytest.mark.parametrize(
    ("filename", "data"),
    [
        ("missing.json", None),
        ("invalid.json", {"source": {"source_id": "SONY-001"}}),
        (
            "invalid_type.json",
            {
                "source": {
                    "source_id": "SONY-001",
                    "source_title": "Manual",
                    "source_reference": "manual.pdf",
                    "source_content": "Source text.",
                },
                "creative_brief": {
                    "project_id": "PROJECT-INVALID",
                    "topic": "Topic",
                    "target_audience": "Audience",
                    "learning_objective": "Objective",
                    "content_format": "video_tutorial",
                    "duration_seconds": "60",
                    "language": "English",
                },
            },
        ),
    ],
)
def test_invalid_input_prevents_notion_and_llm_calls(
    tmp_path: Path,
    filename: str,
    data: dict | None,
) -> None:
    path = tmp_path / filename
    if data is not None:
        path.write_text(json.dumps(data), encoding="utf-8")
    notion = FakeNotionClient([])
    factory_calls: list[str] = []
    llm_calls: list[str] = []

    def should_not_run(input_data):
        llm_calls.append("called")
        raise AssertionError("LLM should not run for invalid input")

    def should_not_initialize_notion():
        factory_calls.append("called")
        raise AssertionError("Notion client should not initialize for invalid input")

    with pytest.raises(integration.IntegrationError, match="Input validation failed") as error:
        integration.run_integration(
            path,
            notion_client_factory=should_not_initialize_notion,
            storyboard_generator=should_not_run,
            evidence_root=tmp_path / "runs",
            progress=lambda message: None,
        )

    assert llm_calls == []
    assert factory_calls == []
    assert notion.project_queries == []
    assert notion.created_records == []
    if filename == "invalid_type.json":
        assert "duration_seconds" in str(error.value)
        assert "valid integer" in str(error.value)
    run_root = tmp_path / "runs"
    summary = read_evidence(run_root, "06_run_summary.json")
    assert summary["last_completed_stage"] == "none"
    assert not (run_directory(run_root) / "01_input.json").exists()


@pytest.mark.parametrize(
    ("data", "expected_text"),
    [
        (
            {"status": "success", "title": "Missing scenes", "warnings": []},
            "LLM response validation failed",
        ),
        (
            {"status": "success", "title": "Missing warnings", "scenes": []},
            "LLM response validation failed",
        ),
    ],
)
def test_invalid_llm_output_prevents_delivery_and_writes_fallback_response_evidence(
    tmp_path: Path,
    data: dict,
    expected_text: str,
) -> None:
    notion = FakeNotionClient([])

    with pytest.raises(integration.IntegrationError, match=expected_text):
        integration.run_integration(
            INPUT_PATH,
            notion_client_factory=lambda: notion,
            storyboard_generator=lambda input_data: RawLLMResponse(data),
            evidence_root=tmp_path,
            progress=lambda message: None,
        )

    assert notion.created_records == []
    run_dir = run_directory(tmp_path)
    assert not (run_dir / "04_output_record.json").exists()
    fallback = json.loads((run_dir / "03_llm_response.json").read_text(encoding="utf-8"))
    assert fallback["available"] is False
    assert (run_dir / "06_run_summary.json").exists()


def test_contextually_invalid_response_is_rejected_after_response_evidence_is_saved(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    data = response_data()
    data["scenes"][1]["source_quote"] = "Not an exact source quote"
    rejected_response = StoryboardResponse.model_validate(data)
    events: list[str] = []
    generator = callback_generator(events, response=rejected_response)
    selected_generator = install_callback_generator(monkeypatch, generator)
    notion = FakeNotionClient(events)

    with pytest.raises(integration.IntegrationError, match="source_quote for scene 2"):
        integration.run_integration(
            INPUT_PATH,
            notion_client_factory=lambda: notion,
            storyboard_generator=selected_generator,
            evidence_root=tmp_path,
            progress=lambda message: None,
        )

    response_evidence = read_evidence(tmp_path, "03_llm_response.json")
    assert response_evidence["available"] is True
    assert "Not an exact source quote" in response_evidence["content"]
    assert notion.created_records == []
    assert not (run_directory(tmp_path) / "04_output_record.json").exists()


def test_insufficient_information_stops_without_output_or_delivery(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    insufficient = StoryboardResponse.model_validate(
        {
            "status": "insufficient_information",
            "title": None,
            "scenes": [],
            "warnings": ["The source is insufficient."],
        }
    )
    events: list[str] = []
    selected_generator = install_callback_generator(
        monkeypatch, callback_generator(events, response=insufficient)
    )
    notion = FakeNotionClient(events)

    with pytest.raises(integration.IntegrationError, match="insufficient_information"):
        integration.run_integration(
            INPUT_PATH,
            notion_client_factory=lambda: notion,
            storyboard_generator=selected_generator,
            evidence_root=tmp_path,
            progress=lambda message: None,
        )

    assert notion.created_records == []
    assert not (run_directory(tmp_path) / "04_output_record.json").exists()
    summary = read_evidence(tmp_path, "06_run_summary.json")
    assert summary["status"] == "failed"


def test_failed_early_duplicate_query_stops_without_llm_or_page(
    tmp_path: Path,
) -> None:
    events: list[str] = []
    notion = FakeNotionClient(
        events,
        project_exists_error=NotionClientError(
            "Bearer sk-test-secret query failed at /Users/test/private.json"
        ),
    )

    with pytest.raises(integration.IntegrationError, match="Early duplicate check failed"):
        integration.run_integration(
            INPUT_PATH,
            notion_client_factory=lambda: notion,
            storyboard_generator=lambda input_data: pytest.fail("LLM must not run"),
            evidence_root=tmp_path,
            progress=lambda message: None,
        )

    assert notion.created_records == []
    summary = read_evidence(tmp_path, "06_run_summary.json")
    assert "Bearer <REDACTED>" in summary["error"]
    assert "<REDACTED_PATH>" in summary["error"]
    assert "sk-test-secret" not in summary["error"]


@pytest.mark.parametrize(
    "destination_response",
    [
        {"object": "database", "id": "page-id"},
        {"object": "page"},
        {"object": "page", "id": ""},
    ],
)
def test_unconfirmed_destination_is_saved_and_not_retried(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    destination_response: dict,
) -> None:
    events: list[str] = []
    notion = FakeNotionClient(events, delivery_result=destination_response)
    selected_generator = install_callback_generator(
        monkeypatch, callback_generator(events)
    )

    with pytest.raises(integration.IntegrationError, match="Destination response"):
        integration.run_integration(
            INPUT_PATH,
            notion_client_factory=lambda: notion,
            storyboard_generator=selected_generator,
            evidence_root=tmp_path,
            progress=lambda message: None,
        )

    assert len(notion.created_records) == 1
    assert events.count("notion.create_storyboard") == 1
    saved_response = read_evidence(tmp_path, "05_notion_response.json")
    assert saved_response["object"] == destination_response["object"]
    if "id" in destination_response:
        assert saved_response["id"] == "<REDACTED_NOTION_IDENTIFIER>"
    else:
        assert "id" not in saved_response
    assert read_evidence(tmp_path, "06_run_summary.json")["status"] == "failed"


def test_ambiguous_destination_exception_is_not_retried(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    events: list[str] = []
    notion = FakeNotionClient(
        events,
        delivery_error=NotionClientError("Notion timed out after page submission"),
    )
    selected_generator = install_callback_generator(
        monkeypatch, callback_generator(events)
    )

    with pytest.raises(integration.IntegrationError, match="Notion delivery failed"):
        integration.run_integration(
            INPUT_PATH,
            notion_client_factory=lambda: notion,
            storyboard_generator=selected_generator,
            evidence_root=tmp_path,
            progress=lambda message: None,
        )

    assert events.count("notion.create_storyboard") == 1
    assert not (run_directory(tmp_path) / "05_notion_response.json").exists()


def test_request_evidence_failure_prevents_llm_call_and_uses_fallback(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    events: list[str] = []
    generator = callback_generator(
        events,
        request_error=EvidenceWriteError("request evidence write failed"),
    )
    selected_generator = install_callback_generator(monkeypatch, generator)
    notion = FakeNotionClient(events)

    with pytest.raises(integration.IntegrationError, match="Evidence writing failed"):
        integration.run_integration(
            INPUT_PATH,
            notion_client_factory=lambda: notion,
            storyboard_generator=selected_generator,
            evidence_root=tmp_path,
            progress=lambda message: None,
        )

    assert "llm.api_call" not in events
    assert notion.created_records == []
    run_dir = run_directory(tmp_path)
    assert (run_dir / "01_input.json").exists()
    assert not (run_dir / "02_llm_request.json").exists()
    assert not (run_dir / "04_output_record.json").exists()
    assert not (run_dir / "05_notion_response.json").exists()
    fallback = read_evidence(tmp_path, "03_llm_response.json")
    assert fallback["available"] is False
    assert fallback["request_state"] == "request_prepared"
    summary = read_evidence(tmp_path, "06_run_summary.json")
    assert summary["status"] == "failed"
    assert summary["request_state"] == "request_prepared"


def test_response_evidence_failure_gets_fallback_and_prevents_delivery(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    events: list[str] = []
    original_write_json = EvidenceWriter.write_json
    failed_once = {"value": False}

    def fail_first_response_write(self, filename, value):
        if filename == "03_llm_response.json" and not failed_once["value"]:
            failed_once["value"] = True
            raise EvidenceWriteError("response evidence write failed")
        return original_write_json(self, filename, value)

    monkeypatch.setattr(EvidenceWriter, "write_json", fail_first_response_write)
    selected_generator = install_callback_generator(
        monkeypatch,
        callback_generator(events),
    )
    notion = FakeNotionClient(events)

    with pytest.raises(integration.IntegrationError, match="Evidence writing failed"):
        integration.run_integration(
            INPUT_PATH,
            notion_client_factory=lambda: notion,
            storyboard_generator=selected_generator,
            evidence_root=tmp_path,
            progress=lambda message: None,
        )

    assert notion.created_records == []
    run_dir = run_directory(tmp_path)
    assert (run_dir / "01_input.json").exists()
    assert (run_dir / "02_llm_request.json").exists()
    assert not (run_dir / "04_output_record.json").exists()
    assert not (run_dir / "05_notion_response.json").exists()
    fallback = read_evidence(tmp_path, "03_llm_response.json")
    assert fallback["available"] is False
    assert fallback["request_state"] == "response_received"
    summary = read_evidence(tmp_path, "06_run_summary.json")
    assert summary["status"] == "failed"
    assert summary["request_state"] == "response_received"


def test_evidence_failure_after_confirmed_creation_is_distinguished(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    events: list[str] = []
    selected_generator = install_callback_generator(
        monkeypatch, callback_generator(events)
    )
    notion = FakeNotionClient(events)
    monkeypatch.setattr(
        EvidenceWriter,
        "write_notion_response",
        lambda self, response: (_ for _ in ()).throw(
            EvidenceWriteError("destination evidence write failed")
        ),
    )

    with pytest.raises(integration.IntegrationError, match="page creation was confirmed"):
        integration.run_integration(
            INPUT_PATH,
            notion_client_factory=lambda: notion,
            storyboard_generator=selected_generator,
            evidence_root=tmp_path,
            progress=lambda message: None,
        )

    assert len(notion.created_records) == 1
    summary = read_evidence(tmp_path, "06_run_summary.json")
    assert "Notion page creation was confirmed" in summary["error"]


def test_failure_summary_write_preserves_original_error_context(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    events: list[str] = []
    notion = FakeNotionClient(
        events,
        project_exists_error=NotionClientError("original duplicate query failure"),
    )
    monkeypatch.setattr(
        EvidenceWriter,
        "write_summary",
        lambda self, **kwargs: (_ for _ in ()).throw(
            EvidenceWriteError("summary write failure")
        ),
    )

    with pytest.raises(integration.IntegrationError) as error:
        integration.run_integration(
            INPUT_PATH,
            notion_client_factory=lambda: notion,
            storyboard_generator=lambda input_data: pytest.fail("LLM must not run"),
            evidence_root=tmp_path,
            progress=lambda message: None,
        )

    message = str(error.value)
    assert "original duplicate query failure" in message
    assert "summary write failure" in message
