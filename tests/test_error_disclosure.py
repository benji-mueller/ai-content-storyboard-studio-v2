"""Regression tests for safe diagnostics using synthetic sensitive values."""

import json
import sys
from pathlib import Path

import pytest
from pydantic import BaseModel, ValidationError, field_validator

from src import evidence, input_validation, integration, notion_client, output_validation
from src.evidence import EvidenceWriteError, EvidenceWriter
from src.error_formatting import format_validation_error
from src.input_validation import load_input_file
from src import llm_transform
from src.notion_client import NotionClientError
from src.output_validation import StoryboardResponse


PROJECT_ROOT = Path(__file__).resolve().parents[1]
INPUT_PATH = PROJECT_ROOT / "examples" / "input_valid.json"
LLM_RESPONSE_PATH = PROJECT_ROOT / "examples" / "llm_response.json"
OUTPUT_RECORD_PATH = PROJECT_ROOT / "examples" / "output_record.json"


def _valid_input_data() -> dict:
    return json.loads(INPUT_PATH.read_text(encoding="utf-8"))


def _valid_response() -> StoryboardResponse:
    return StoryboardResponse.model_validate(
        json.loads(LLM_RESPONSE_PATH.read_text(encoding="utf-8"))
    )


def _invoke_main(monkeypatch: pytest.MonkeyPatch, argv: list[str], main) -> int:
    monkeypatch.setattr(sys, "argv", argv)
    return main()


def test_input_cli_does_not_echo_sensitive_invalid_values(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    secret = "synthetic-input-secret-7f3a"
    data = _valid_input_data()
    data["creative_brief"]["duration_seconds"] = secret
    path = tmp_path / "invalid-input.json"
    path.write_text(json.dumps(data), encoding="utf-8")

    result = _invoke_main(
        monkeypatch,
        ["input_validation.py", str(path)],
        input_validation.main,
    )

    captured = capsys.readouterr()
    assert result == 1
    assert "creative_brief.duration_seconds" in captured.err
    assert "int_type" in captured.err
    assert secret not in captured.err
    assert captured.out == ""


def test_output_cli_does_not_echo_sensitive_invalid_values(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    secret = "synthetic-response-secret-8b2c"
    data = json.loads(LLM_RESPONSE_PATH.read_text(encoding="utf-8"))
    data["scenes"][0]["duration_seconds"] = secret
    response_path = tmp_path / "invalid-response.json"
    response_path.write_text(json.dumps(data), encoding="utf-8")

    result = _invoke_main(
        monkeypatch,
        ["output_validation.py", str(response_path), str(INPUT_PATH)],
        output_validation.main,
    )

    captured = capsys.readouterr()
    assert result == 1
    assert "scenes.0.duration_seconds" in captured.err
    assert "int_type" in captured.err
    assert secret not in captured.err
    assert captured.out == ""


def test_llm_cli_does_not_echo_sensitive_invalid_values(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    secret = "synthetic-llm-cli-secret-9c1d"
    data = _valid_input_data()
    data["creative_brief"]["duration_seconds"] = secret
    path = tmp_path / "invalid-llm-input.json"
    path.write_text(json.dumps(data), encoding="utf-8")

    result = _invoke_main(
        monkeypatch,
        ["llm_transform.py", str(path)],
        __import__("src.llm_transform", fromlist=["main"]).main,
    )

    captured = capsys.readouterr()
    assert result == 1
    assert "creative_brief.duration_seconds" in captured.err
    assert secret not in captured.err


def test_notion_cli_does_not_echo_sensitive_invalid_values(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    secret = "synthetic-notion-input-secret-ad4e"
    data = json.loads(OUTPUT_RECORD_PATH.read_text(encoding="utf-8"))
    data["duration_seconds"] = secret
    path = tmp_path / "invalid-output-record.json"
    path.write_text(json.dumps(data), encoding="utf-8")

    monkeypatch.setattr(notion_client, "load_dotenv", lambda **kwargs: False)
    monkeypatch.setenv("NOTION_API_KEY", "synthetic-notion-key")
    monkeypatch.setenv("NOTION_DATA_SOURCE_ID", "synthetic-data-source")
    result = _invoke_main(
        monkeypatch,
        ["notion_client.py", "--deliver", str(path)],
        notion_client.main,
    )

    captured = capsys.readouterr()
    assert result == 1
    assert "Output record validation failed" in captured.err
    assert secret not in captured.err
    assert captured.out == ""


def test_evidence_write_error_does_not_expose_private_path(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    writer = EvidenceWriter("PROJECT-DISCLOSURE", tmp_path)
    private_path = str(writer.run_dir / "private-sensitive-file.json")

    monkeypatch.setattr(
        evidence.os,
        "link",
        lambda *args: (_ for _ in ()).throw(OSError(private_path)),
    )

    with pytest.raises(EvidenceWriteError) as error:
        writer.write_json("01_output.json", {"safe": True})

    assert private_path not in str(error.value)
    assert "Could not write evidence file" in str(error.value)


class _SuccessfulNotion:
    def project_exists(self, project_id: str) -> bool:
        return False

    def create_storyboard(self, record: dict) -> dict:
        return {
            "object": "page",
            "id": "synthetic-private-page-id-1234",
            "url": "https://app.notion.com/synthetic-private-page",
        }


def test_progress_messages_do_not_expose_private_page_identifier(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    private_page_id = "synthetic-private-page-id-1234"
    progress_messages: list[str] = []

    integration.run_integration(
        INPUT_PATH,
        notion_client_factory=_SuccessfulNotion,
        storyboard_generator=lambda input_data: _valid_response(),
        evidence_root=tmp_path,
        progress=progress_messages.append,
    )

    assert any("delivered successfully" in message for message in progress_messages)
    assert private_page_id not in "\n".join(progress_messages)
    assert capsys.readouterr().out == ""


class _SensitiveDuplicateNotion:
    def project_exists(self, project_id: str) -> bool:
        raise NotionClientError(
            "duplicate lookup failed for sk-test-sensitive /Users/private/project"
        )


def test_combined_failure_does_not_reintroduce_sensitive_error_details(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def fail_summary(self, **kwargs):
        raise EvidenceWriteError("summary failed at /Users/private/evidence")

    monkeypatch.setattr(EvidenceWriter, "write_summary", fail_summary)

    with pytest.raises(integration.IntegrationError) as error:
        integration.run_integration(
            INPUT_PATH,
            notion_client_factory=_SensitiveDuplicateNotion,
            storyboard_generator=lambda input_data: _valid_response(),
            evidence_root=tmp_path,
            progress=lambda message: None,
        )

    message = str(error.value)
    assert "sk-test-sensitive" not in message
    assert "/Users/private/evidence" not in message
    assert "duplicate lookup failed" in message


def test_summary_sanitization_preserves_category_without_sensitive_values() -> None:
    sanitized = evidence.sanitize_error_message(
        Exception(
            "Notion delivery failed for sk-test-sensitive at "
            "/Users/private/project with HTTP 403"
        )
    )

    assert "Notion delivery failed" in sanitized
    assert "HTTP 403" in sanitized
    assert "sk-test-sensitive" not in sanitized
    assert "/Users/private/project" not in sanitized


def test_sensitive_unexpected_field_name_is_not_in_formatted_location() -> None:
    data = _valid_input_data()
    data["synthetic-secret-field-sk-1234"] = "value"

    with pytest.raises(ValidationError) as error:
        input_validation.InputData.model_validate(data)

    formatted = format_validation_error(error.value)
    assert "<unexpected-field>" in formatted
    assert "synthetic-secret-field-sk-1234" not in formatted
    assert "extra_forbidden" in formatted


def test_custom_validator_message_is_replaced_by_safe_category() -> None:
    secret = "synthetic-custom-validator-secret-5678"

    class SensitiveModel(BaseModel):
        duration_seconds: str

        @field_validator("duration_seconds")
        @classmethod
        def reject_value(cls, value: str) -> str:
            raise ValueError(f"rejected value: {secret}")

    with pytest.raises(ValidationError) as error:
        SensitiveModel(duration_seconds="input")

    formatted = format_validation_error(error.value)
    assert "Value failed validation" in formatted
    assert "value_error" in formatted
    assert secret not in formatted


def test_invalid_utf8_output_file_does_not_expose_path(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    path = tmp_path / "private-output-record.json"
    path.write_bytes(b'{"status": "success", "title": "\xff"}')

    result = _invoke_main(
        monkeypatch,
        ["output_validation.py", str(path), str(INPUT_PATH)],
        output_validation.main,
    )

    captured = capsys.readouterr()
    assert result == 1
    assert "UTF-8" in captured.err
    assert str(path) not in captured.err


def test_empty_system_prompt_does_not_expose_path(tmp_path: Path) -> None:
    path = tmp_path / "private-system-prompt.txt"
    path.write_text("  \n", encoding="utf-8")

    with pytest.raises(llm_transform.LLMTransformError) as error:
        llm_transform.load_system_prompt(path)

    assert "System prompt is empty" in str(error.value)
    assert str(path) not in str(error.value)


def test_llm_cli_reports_invalid_utf8_without_exposing_path(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    path = tmp_path / "private-input.json"
    path.write_bytes(b'{"source": "\xff"}')

    result = _invoke_main(
        monkeypatch,
        ["llm_transform.py", str(path)],
        llm_transform.main,
    )

    captured = capsys.readouterr()
    assert result == 1
    assert "not valid UTF-8" in captured.err
    assert str(path) not in captured.err
    assert captured.out == ""


def test_llm_cli_reports_file_read_error_without_exposing_path(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    path = tmp_path / "private-missing-input.json"

    result = _invoke_main(
        monkeypatch,
        ["llm_transform.py", str(path)],
        llm_transform.main,
    )

    captured = capsys.readouterr()
    assert result == 1
    assert "local input file not found" in captured.err
    assert str(path) not in captured.err
    assert captured.out == ""


def test_integration_validation_failure_sanitizes_exception_and_summary(
    tmp_path: Path,
) -> None:
    secret = "synthetic-integration-secret-9012"  # gitleaks:allow
    data = _valid_input_data()
    data["creative_brief"]["duration_seconds"] = secret
    input_path = tmp_path / "private-input.json"
    input_path.write_text(json.dumps(data), encoding="utf-8")
    evidence_root = tmp_path / "runs"

    with pytest.raises(integration.IntegrationError) as error:
        integration.run_integration(
            input_path,
            notion_client_factory=lambda: pytest.fail("Notion must not initialize"),
            storyboard_generator=lambda input_data: pytest.fail("LLM must not run"),
            evidence_root=evidence_root,
            progress=lambda message: None,
        )

    assert secret not in str(error.value)
    summary_paths = list(evidence_root.glob("*/06_run_summary.json"))
    assert len(summary_paths) == 1
    summary = json.loads(summary_paths[0].read_text(encoding="utf-8"))
    assert summary["status"] == "failed"
    assert "duration_seconds" in summary["error"]
    assert "int_type" in summary["error"]
    assert secret not in summary["error"]
