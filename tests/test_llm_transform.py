"""Tests for the OpenAI storyboard transformation boundary.

All OpenAI calls in this module are replaced with a small fake client.  The
tests never read the real .env file and never contact OpenAI or Notion.
"""

import copy
import json
import sys
from pathlib import Path
from types import SimpleNamespace

import httpx2
import pytest
from openai import APIResponseValidationError, AuthenticationError, RateLimitError
from pydantic import ValidationError

from src import llm_transform
from src.input_validation import InputData, load_input_file
from src.output_validation import StoryboardResponse


PROJECT_ROOT = Path(__file__).resolve().parents[1]
INPUT_PATH = PROJECT_ROOT / "examples" / "input_valid.json"
RESPONSE_PATH = PROJECT_ROOT / "examples" / "llm_response.json"
_UNSET = object()


def valid_input() -> InputData:
    return load_input_file(INPUT_PATH)


def valid_response_data() -> dict:
    return json.loads(RESPONSE_PATH.read_text(encoding="utf-8"))


def parsed_response(data: dict | None = None) -> StoryboardResponse:
    return StoryboardResponse.model_validate(data or valid_response_data())


def completion_for(
    response: StoryboardResponse | None = None,
    *,
    model: str = "gpt-test-returned",
    usage: object | None = None,
    content: str | None | object = _UNSET,
    finish_reason: str = "stop",
    refusal: str | None = None,
    parsed: object | None = None,
) -> SimpleNamespace:
    if content is _UNSET:
        content = response.model_dump_json() if response is not None else None
    message = SimpleNamespace(
        content=content,
        parsed=parsed if parsed is not None else response,
        refusal=refusal,
    )
    choice = SimpleNamespace(message=message, finish_reason=finish_reason)
    return SimpleNamespace(model=model, usage=usage, choices=[choice])


@pytest.fixture(autouse=True)
def block_external_openai_and_dotenv(monkeypatch: pytest.MonkeyPatch):
    """Make accidental live calls and real dotenv loading fail immediately."""

    monkeypatch.setattr(
        llm_transform,
        "OpenAI",
        lambda **kwargs: pytest.fail("Unexpected real OpenAI client construction"),
    )
    monkeypatch.setattr(
        llm_transform,
        "load_dotenv",
        lambda **kwargs: pytest.fail("Unexpected real .env loading"),
    )


class FakeCompletions:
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
            completions=FakeCompletions(self.__class__.next_result)
        )
        self.__class__.instances.append(self)


@pytest.fixture
def fake_openai(monkeypatch: pytest.MonkeyPatch):
    FakeOpenAI.instances = []
    FakeOpenAI.next_result = completion_for(parsed_response())
    monkeypatch.setattr(llm_transform, "OpenAI", FakeOpenAI)
    # The live path normally loads .env.  Make this test suite independent of it.
    monkeypatch.setattr(llm_transform, "load_dotenv", lambda **kwargs: False)
    monkeypatch.setenv("OPENAI_API_KEY", "test-key-not-real")
    monkeypatch.setenv("OPENAI_MODEL", "gpt-test-requested")
    return FakeOpenAI


def test_request_separates_system_and_user_messages_and_includes_allowed_fields() -> None:
    request = llm_transform.prepare_request(
        valid_input(), model="gpt-test-requested"
    )

    assert [message["role"] for message in request["messages"]] == ["system", "user"]
    assert request["messages"][0]["content"] == llm_transform.load_system_prompt()
    user_context = json.loads(request["messages"][1]["content"])
    assert set(user_context) == {
        "source_title",
        "source_content",
        "topic",
        "target_audience",
        "learning_objective",
        "content_format",
        "duration_seconds",
        "language",
        "tone",
        "visual_style",
    }
    assert user_context["learning_objective"] == valid_input().creative_brief.learning_objective


def test_request_includes_optional_additional_instructions_when_supplied() -> None:
    input_data = valid_input()
    input_data.creative_brief.additional_instructions = "Keep the demonstration concise."

    request = llm_transform.prepare_request(input_data, model="gpt-test-requested")
    user_context = json.loads(request["messages"][1]["content"])

    assert user_context["additional_instructions"] == "Keep the demonstration concise."


def test_request_omits_optional_fields_when_absent() -> None:
    input_data = valid_input()
    input_data.creative_brief.tone = None
    input_data.creative_brief.visual_style = None
    input_data.creative_brief.additional_instructions = None

    request = llm_transform.prepare_request(input_data, model="gpt-test-requested")
    user_context = json.loads(request["messages"][1]["content"])

    assert "tone" not in user_context
    assert "visual_style" not in user_context
    assert "additional_instructions" not in user_context


def test_request_excludes_internal_metadata_and_credentials() -> None:
    request = llm_transform.prepare_request(valid_input(), model="gpt-test-requested")
    request_text = json.dumps(request["messages"])

    for forbidden in [
        "project_id",
        "source_id",
        "source_reference",
        "source_pages",
        "OPENAI_API_KEY",
        "NOTION_API_KEY",
        "test-key-not-real",
    ]:
        assert forbidden not in request_text


def test_prepare_request_uses_model_and_structured_response_schema() -> None:
    request = llm_transform.prepare_request(valid_input(), model="gpt-test-requested")

    assert request["model"] == "gpt-test-requested"
    assert request["response_format"] is StoryboardResponse


def test_request_for_evidence_is_application_level_and_credential_free() -> None:
    request = llm_transform.prepare_request(valid_input(), model="gpt-test-requested")

    evidence = llm_transform._request_for_evidence(request)

    assert "Application-level representation" in evidence["evidence_scope"]
    assert evidence["response_format"]["name"] == "StoryboardResponse"
    assert evidence["response_format"]["strict"] is True
    assert "test-key-not-real" not in json.dumps(evidence)


def test_dry_run_does_not_require_credentials_or_call_openai(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    monkeypatch.delenv("OPENAI_MODEL", raising=False)
    monkeypatch.setattr(
        llm_transform,
        "OpenAI",
        lambda **kwargs: pytest.fail("dry-run attempted to construct OpenAI"),
    )
    monkeypatch.setattr(
        sys,
        "argv",
        ["llm_transform.py", str(INPUT_PATH), "--dry-run"],
    )

    assert llm_transform.main() == 0
    output = capsys.readouterr().out
    assert '"response_format": "StoryboardResponse"' in output
    assert "OPENAI_API_KEY" not in output


@pytest.mark.parametrize("prompt_setup", ["missing", "directory", "empty"])
def test_missing_or_unreadable_system_prompt_is_reported(
    tmp_path: Path, prompt_setup: str
) -> None:
    if prompt_setup == "missing":
        prompt_path = tmp_path / "missing.txt"
    elif prompt_setup == "directory":
        prompt_path = tmp_path / "prompt-directory"
        prompt_path.mkdir()
    else:
        prompt_path = tmp_path / "empty.txt"
        prompt_path.write_text("  \n", encoding="utf-8")

    with pytest.raises(llm_transform.LLMTransformError, match="(?i)system prompt"):
        llm_transform.load_system_prompt(prompt_path)


def test_invalid_utf8_system_prompt_is_reported_as_prompt_error(tmp_path: Path) -> None:
    prompt_path = tmp_path / "invalid_prompt.txt"
    prompt_path.write_bytes(b"valid text\xff")

    with pytest.raises(llm_transform.LLMTransformError, match="(?i)system prompt"):
        llm_transform.load_system_prompt(prompt_path)


def test_successful_structured_response_uses_expected_request_and_timeout(
    fake_openai, monkeypatch: pytest.MonkeyPatch
) -> None:
    usage = SimpleNamespace(prompt_tokens=10, completion_tokens=20, total_tokens=30)
    fake_openai.next_result = completion_for(  # type: ignore[attr-defined]
        parsed_response(), usage=usage
    )
    # The fixture reads the class attribute when a client instance is created.
    fake_openai.instances.clear()
    result = llm_transform.generate_storyboard(valid_input())

    client = fake_openai.instances[0]
    call = client.chat.completions.calls[0]
    assert isinstance(result, StoryboardResponse)
    assert client.init_kwargs["timeout"] == llm_transform.REQUEST_TIMEOUT_SECONDS
    assert client.init_kwargs["max_retries"] == 0
    assert call["model"] == "gpt-test-requested"
    assert call["response_format"] is StoryboardResponse
    assert call["timeout"] == llm_transform.REQUEST_TIMEOUT_SECONDS


def test_successful_transformation_invokes_sdk_parse_exactly_once(fake_openai) -> None:
    llm_transform.generate_storyboard(valid_input())

    client = fake_openai.instances[0]
    assert len(client.chat.completions.calls) == 1


def test_metrics_include_requested_returned_model_usage_and_duration(fake_openai) -> None:
    usage = SimpleNamespace(prompt_tokens=10, completion_tokens=20, total_tokens=30)
    fake_openai.next_result = completion_for(parsed_response(), usage=usage)
    metrics_calls: list[dict] = []

    llm_transform.generate_storyboard(
        valid_input(), on_metrics=lambda metrics: metrics_calls.append(metrics.copy())
    )

    assert metrics_calls[-1]["requested_model"] == "gpt-test-requested"
    assert metrics_calls[-1]["actual_returned_model"] == "gpt-test-returned"
    assert metrics_calls[-1]["input_tokens"] == 10
    assert metrics_calls[-1]["output_tokens"] == 20
    assert metrics_calls[-1]["total_tokens"] == 30
    assert metrics_calls[-1]["openai_call_duration_seconds"] is not None
    assert metrics_calls[-1]["openai_call_duration_seconds"] >= 0


def test_returned_model_is_forwarded_even_when_usage_is_unavailable(fake_openai) -> None:
    fake_openai.next_result = completion_for(parsed_response(), usage=None)
    metrics_calls: list[dict] = []

    llm_transform.generate_storyboard(
        valid_input(), on_metrics=lambda metrics: metrics_calls.append(metrics.copy())
    )

    metrics = metrics_calls[-1]
    assert metrics["actual_returned_model"] == "gpt-test-returned"
    assert metrics["input_tokens"] is None
    assert metrics["output_tokens"] is None
    assert metrics["total_tokens"] is None


def test_callbacks_have_ordered_request_response_and_evidence_states(fake_openai) -> None:
    events: list[str] = []

    llm_transform.generate_storyboard(
        valid_input(),
        on_state=lambda state: events.append(f"state:{state}"),
        on_request=lambda request: events.append("request"),
        on_response=lambda response: events.append("response"),
        on_metrics=lambda metrics: events.append("metrics"),
    )

    assert events.index("state:request_prepared") < events.index("request")
    assert events.index("request") < events.index("state:api_call_attempted")
    assert events.index("state:api_call_attempted") < events.index("state:response_received")
    assert events.index("state:response_received") < events.index("response")


@pytest.mark.parametrize("missing", ["OPENAI_API_KEY", "OPENAI_MODEL"])
def test_missing_api_configuration_stops_before_openai_call(
    monkeypatch: pytest.MonkeyPatch, missing: str
) -> None:
    monkeypatch.setattr(llm_transform, "load_dotenv", lambda **kwargs: False)
    monkeypatch.setenv("OPENAI_API_KEY", "test-key-not-real")
    monkeypatch.setenv("OPENAI_MODEL", "gpt-test-requested")
    monkeypatch.delenv(missing)
    monkeypatch.setattr(
        llm_transform,
        "OpenAI",
        lambda **kwargs: pytest.fail("OpenAI should not be constructed"),
    )

    with pytest.raises(llm_transform.LLMTransformError, match="Missing required configuration"):
        llm_transform.generate_storyboard(valid_input())


def test_authentication_error_is_safe_and_reports_status(fake_openai) -> None:
    response = httpx2.Response(401, request=httpx2.Request("POST", "https://api.openai.com"))
    fake_openai.next_result = AuthenticationError(
        "secret-token-must-not-leak", response=response, body={"secret": "value"}
    )

    with pytest.raises(llm_transform.LLMTransformError) as error:
        llm_transform.generate_storyboard(valid_input())

    assert "HTTP 401" in str(error.value)
    assert "secret" not in str(error.value)
    assert "token" not in str(error.value).lower()


def test_rate_limit_error_is_safe_and_reports_status(fake_openai) -> None:
    response = httpx2.Response(429, request=httpx2.Request("POST", "https://api.openai.com"))
    fake_openai.next_result = RateLimitError(
        "secret-token-must-not-leak", response=response, body={"secret": "value"}
    )

    with pytest.raises(llm_transform.LLMTransformError, match="HTTP 429"):
        llm_transform.generate_storyboard(valid_input())


@pytest.mark.parametrize(
    ("exception", "message"),
    [
        (
            llm_transform.APIConnectionError(
                request=httpx2.Request("POST", "https://api.openai.com")
            ),
            "Could not connect",
        ),
        (
            llm_transform.APITimeoutError(
                request=httpx2.Request("POST", "https://api.openai.com")
            ),
            "timed out",
        ),
    ],
)
def test_connection_and_timeout_errors_are_clear(fake_openai, exception, message: str) -> None:
    fake_openai.next_result = exception

    with pytest.raises(llm_transform.LLMTransformError, match=message):
        llm_transform.generate_storyboard(valid_input())


@pytest.mark.parametrize(
    "exception",
    [
        llm_transform.APIConnectionError(
            request=httpx2.Request("POST", "https://api.openai.com")
        ),
        llm_transform.APITimeoutError(
            request=httpx2.Request("POST", "https://api.openai.com")
        ),
    ],
)
def test_api_exception_records_attempt_state_and_available_timing(
    fake_openai, exception: Exception
) -> None:
    fake_openai.next_result = exception
    states: list[str] = []
    metrics_calls: list[dict] = []

    with pytest.raises(llm_transform.LLMTransformError):
        llm_transform.generate_storyboard(
            valid_input(),
            on_state=states.append,
            on_metrics=lambda metrics: metrics_calls.append(metrics.copy()),
        )

    assert states == ["request_prepared", "api_call_attempted"]
    assert metrics_calls
    assert metrics_calls[-1]["openai_call_duration_seconds"] is not None
    assert metrics_calls[-1]["openai_call_duration_seconds"] >= 0
    assert "response_received" not in states


def test_request_evidence_callback_failure_prevents_api_call(fake_openai) -> None:
    states: list[str] = []

    def reject_request(request: dict) -> None:
        raise RuntimeError("request evidence sink unavailable")

    with pytest.raises(RuntimeError, match="evidence sink unavailable"):
        llm_transform.generate_storyboard(
            valid_input(), on_request=reject_request, on_state=states.append
        )

    assert states == ["request_prepared"]
    assert fake_openai.instances == []


def test_other_api_error_reports_status_without_body_or_headers(fake_openai) -> None:
    error = llm_transform.APIError(
        "Authorization: secret-token",
        httpx2.Request("POST", "https://api.openai.com"),
        body={"private": "value"},
    )
    error.status_code = 500
    fake_openai.next_result = error

    with pytest.raises(llm_transform.LLMTransformError) as raised:
        llm_transform.generate_storyboard(valid_input())

    assert str(raised.value) == "OpenAI request failed (HTTP 500)"


def test_malformed_json_syntax_is_reported(fake_openai) -> None:
    with pytest.raises(ValidationError) as validation_error:
        StoryboardResponse.model_validate_json('{"status": "success"')
    fake_openai.next_result = validation_error.value

    with pytest.raises(llm_transform.LLMTransformError, match="could not be parsed"):
        llm_transform.generate_storyboard(valid_input())


def test_valid_json_with_missing_required_fields_is_reported(fake_openai) -> None:
    with pytest.raises(ValidationError) as validation_error:
        StoryboardResponse.model_validate_json('{"status": "success"}')
    fake_openai.next_result = validation_error.value

    with pytest.raises(llm_transform.LLMTransformError, match="could not be parsed"):
        llm_transform.generate_storyboard(valid_input())


def test_sdk_response_validation_error_is_reported(fake_openai) -> None:
    response = httpx2.Response(
        200,
        request=httpx2.Request("POST", "https://api.openai.com"),
        content=b'{"choices": []}',
    )
    fake_openai.next_result = APIResponseValidationError(
        response, {"choices": []}, message="invalid structured response"
    )

    with pytest.raises(llm_transform.LLMTransformError, match="could not be parsed"):
        llm_transform.generate_storyboard(valid_input())


def test_empty_choices_are_reported_and_content_is_unavailable(fake_openai) -> None:
    fake_openai.next_result = SimpleNamespace(
        model="gpt-test-returned", usage=None, choices=[]
    )
    states: list[str] = []

    with pytest.raises(llm_transform.LLMTransformError, match="no choices"):
        llm_transform.generate_storyboard(valid_input(), on_state=states.append)

    assert "response_received" in states
    assert "response_content_unavailable" in states


def test_missing_parsed_response_is_reported(fake_openai) -> None:
    fake_openai.next_result = completion_for(parsed=None, content="{}")

    with pytest.raises(llm_transform.LLMTransformError, match="no structured"):
        llm_transform.generate_storyboard(valid_input())


def test_refusal_is_reported_and_available_response_is_captured(fake_openai) -> None:
    fake_openai.next_result = completion_for(
        parsed=None, content=None, refusal="policy refusal"
    )
    responses: list[dict] = []

    with pytest.raises(llm_transform.LLMTransformError, match="refused"):
        llm_transform.generate_storyboard(valid_input(), on_response=responses.append)

    assert responses[0]["content"] is None
    assert responses[0]["refusal"] == "policy refusal"


@pytest.mark.parametrize(
    ("finish_reason", "message"),
    [
        ("length", "incomplete"),
        ("content_filter", "content filtering"),
    ],
)
def test_incomplete_and_content_filtered_responses_are_reported(
    fake_openai, finish_reason: str, message: str
) -> None:
    fake_openai.next_result = completion_for(
        parsed=None, content='{"status":"success"}', finish_reason=finish_reason
    )

    with pytest.raises(llm_transform.LLMTransformError, match=message):
        llm_transform.generate_storyboard(valid_input())


@pytest.mark.parametrize(
    ("exception", "message"),
    [
        (
            llm_transform.LengthFinishReasonError(
                completion=SimpleNamespace(usage=None)
            ),
            "incomplete",
        ),
        (
            llm_transform.ContentFilterFinishReasonError(
                completion=SimpleNamespace()
            ),
            "content filtering",
        ),
    ],
)
def test_sdk_finish_reason_exceptions_are_reported(
    fake_openai, exception: Exception, message: str
) -> None:
    fake_openai.next_result = exception

    with pytest.raises(llm_transform.LLMTransformError, match=message):
        llm_transform.generate_storyboard(valid_input())


def test_unexpected_parsed_response_type_is_rejected(fake_openai) -> None:
    fake_openai.next_result = completion_for(
        parsed="not a StoryboardResponse",
        content='{"status":"success"}',
    )

    with pytest.raises(llm_transform.LLMTransformError, match="unexpected structured"):
        llm_transform.generate_storyboard(valid_input())


def test_insufficient_information_response_is_validated_but_not_repaired(fake_openai) -> None:
    data = {
        "status": "insufficient_information",
        "title": None,
        "scenes": [],
        "warnings": ["The source does not contain the requested information."],
    }
    fake_openai.next_result = completion_for(parsed_response(data))

    result = llm_transform.generate_storyboard(valid_input())

    assert result.status == "insufficient_information"
    assert result.warnings


@pytest.mark.parametrize(
    ("change", "message"),
    [
        (
            {"scenes": {"source_quote": "not in source"}},
            "Contextual storyboard validation failed",
        ),
        (
            {"scenes": {"duration_seconds": 1}},
            "Contextual storyboard validation failed",
        ),
    ],
)
def test_contextual_validation_failures_are_rejected_and_response_is_preserved(
    fake_openai, change: dict, message: str
) -> None:
    data = valid_response_data()
    if "source_quote" in change["scenes"]:
        data["scenes"][1]["source_quote"] = change["scenes"]["source_quote"]
    else:
        data["scenes"][0]["duration_seconds"] = change["scenes"]["duration_seconds"]
    rejected_response = parsed_response(data)
    fake_openai.next_result = completion_for(rejected_response)
    responses: list[dict] = []

    with pytest.raises(llm_transform.LLMTransformError, match=message) as error:
        llm_transform.generate_storyboard(valid_input(), on_response=responses.append)

    assert responses
    assert responses[0]["content"] == rejected_response.model_dump_json()
    if "source_quote" in change["scenes"]:
        assert "not in source" in responses[0]["content"]
        assert repr("not in source") in str(error.value)
    else:
        assert "expected 60, got 53" in str(error.value)


def test_response_evidence_contains_metrics_and_available_content(fake_openai) -> None:
    usage = SimpleNamespace(prompt_tokens=1, completion_tokens=2, total_tokens=3)
    fake_openai.next_result = completion_for(parsed_response(), usage=usage)
    responses: list[dict] = []

    llm_transform.generate_storyboard(valid_input(), on_response=responses.append)

    evidence = responses[0]
    assert evidence["requested_model"] == "gpt-test-requested"
    assert evidence["model"] == "gpt-test-returned"
    assert evidence["usage"] == {
        "input_tokens": 1,
        "output_tokens": 2,
        "total_tokens": 3,
    }
    assert evidence["content"] == parsed_response().model_dump_json()
    assert evidence["openai_call_duration_seconds"] is not None


def test_generate_storyboard_does_not_mutate_input_or_parsed_response(fake_openai) -> None:
    input_data = valid_input()
    input_before = copy.deepcopy(input_data.model_dump())
    response_model = parsed_response()
    response_before = copy.deepcopy(response_model.model_dump())
    fake_openai.next_result = completion_for(response_model)

    llm_transform.generate_storyboard(input_data)

    assert input_data.model_dump() == input_before
    assert response_model.model_dump() == response_before
