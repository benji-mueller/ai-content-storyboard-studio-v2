"""Isolated tests for per-run evidence collection."""

import json
from datetime import datetime
from pathlib import Path

import pytest

from src import evidence
from src.evidence import EvidenceWriteError, EvidenceWriter, sanitize_error_message


def load_json(path: Path) -> object:
    return json.loads(path.read_text(encoding="utf-8"))


def test_run_directory_is_created_with_safe_project_component(tmp_path: Path) -> None:
    writer = EvidenceWriter("PROJECT/../unsafe id", tmp_path)

    assert writer.run_dir.is_dir()
    assert writer.run_dir.parent == tmp_path
    assert "/" not in writer.run_dir.name
    assert writer.run_path == str(writer.run_dir)


def test_repeated_project_runs_get_unique_directories(tmp_path: Path) -> None:
    first = EvidenceWriter("PROJECT-001", tmp_path)
    second = EvidenceWriter("PROJECT-001", tmp_path)

    assert first.run_dir != second.run_dir
    assert first.run_dir.exists()
    assert second.run_dir.exists()


@pytest.mark.parametrize("project_id", [None, "", "../../", "C:\\temp\\secret"])
def test_missing_and_unusual_project_ids_stay_inside_root(
    tmp_path: Path, project_id: str | None
) -> None:
    writer = EvidenceWriter(project_id, tmp_path)

    assert writer.run_dir.parent == tmp_path
    assert writer.run_dir.is_dir()
    assert "/" not in writer.run_dir.name
    assert "\\" not in writer.run_dir.name


def test_existing_run_folder_is_not_overwritten(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    fixed_datetime = datetime(2026, 12, 16, 12, 0, 0)
    monkeypatch.setattr(evidence, "datetime", type("FixedDateTime", (), {
        "now": staticmethod(lambda timezone=None: fixed_datetime),
    }))
    monkeypatch.setattr(evidence, "uuid4", lambda: type("UUID", (), {"hex": "a" * 32})())

    first = EvidenceWriter("PROJECT-001", tmp_path)
    marker = first.run_dir / "marker.txt"
    marker.write_text("keep", encoding="utf-8")

    with pytest.raises(EvidenceWriteError, match="Could not create evidence run folder"):
        EvidenceWriter("PROJECT-001", tmp_path)

    assert marker.read_text(encoding="utf-8") == "keep"


def test_write_json_creates_expected_utf8_json_with_nested_values(tmp_path: Path) -> None:
    writer = EvidenceWriter("PROJECT-001", tmp_path)
    value = {
        "title": "Café — 第一张照片",
        "nested": {"items": [1, None, True, "текст"]},
    }

    path = writer.write_json("01_input.json", value)

    assert path == writer.run_dir / "01_input.json"
    assert writer.has_file("01_input.json")
    assert load_json(path) == value
    assert "Café" in path.read_text(encoding="utf-8")


def test_write_json_uses_exclusive_creation_and_preserves_existing_file(
    tmp_path: Path,
) -> None:
    writer = EvidenceWriter("PROJECT-001", tmp_path)
    writer.write_json("01_input.json", {"version": 1})

    with pytest.raises(EvidenceWriteError):
        writer.write_json("01_input.json", {"version": 2})

    assert load_json(writer.run_dir / "01_input.json") == {"version": 1}


def test_write_json_rejects_relative_filename_traversal(tmp_path: Path) -> None:
    writer = EvidenceWriter("PROJECT-001", tmp_path)
    outside_run_dir = tmp_path / "escaped.json"

    with pytest.raises(EvidenceWriteError):
        writer.write_json("../escaped.json", {"unsafe": True})

    assert not outside_run_dir.exists()


def test_write_json_rejects_absolute_filename(tmp_path: Path) -> None:
    writer = EvidenceWriter("PROJECT-001", tmp_path)
    outside_run_dir = tmp_path / "absolute.json"

    with pytest.raises(EvidenceWriteError):
        writer.write_json(str(outside_run_dir), {"unsafe": True})

    assert not outside_run_dir.exists()


def test_has_file_rejects_relative_filename_traversal(tmp_path: Path) -> None:
    writer = EvidenceWriter("PROJECT-001", tmp_path)
    outside_run_dir = tmp_path / "existing.json"
    outside_run_dir.write_text("{}", encoding="utf-8")

    assert writer.has_file("../existing.json") is False


def test_controlled_partial_write_failure_leaves_no_final_or_temporary_file(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    writer = EvidenceWriter("PROJECT-001", tmp_path)

    original_open = Path.open

    class PartialWriter:
        def __init__(self, output_file):
            self.output_file = output_file

        def __enter__(self):
            return self

        def __exit__(self, *args):
            self.output_file.close()

        def write(self, text: str) -> None:
            self.output_file.write(text[:8])
            raise OSError("simulated partial write failure")

        def flush(self) -> None:
            self.output_file.flush()

    def controlled_open(path: Path, *args, **kwargs):
        output_file = original_open(path, *args, **kwargs)
        if path.name.startswith(".02_partial.json."):
            return PartialWriter(output_file)
        return output_file

    monkeypatch.setattr(evidence.Path, "open", controlled_open)

    with pytest.raises(EvidenceWriteError, match="Could not write evidence file"):
        writer.write_json("02_partial.json", {"complete": False})

    partial_path = writer.run_dir / "02_partial.json"
    assert not partial_path.exists()
    assert list(writer.run_dir.glob(".02_partial.json.*.tmp")) == []
    assert writer.has_file("02_partial.json") is False


def test_serialization_failure_creates_no_artifact(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    writer = EvidenceWriter("PROJECT-001", tmp_path)

    def fail_serialization(*args, **kwargs):
        raise TypeError("simulated serialization failure")

    monkeypatch.setattr(evidence.json, "dumps", fail_serialization)

    with pytest.raises(EvidenceWriteError, match="Could not serialize evidence file"):
        writer.write_json("03_serialization.json", {"value": object()})

    assert not (writer.run_dir / "03_serialization.json").exists()
    assert list(writer.run_dir.glob(".03_serialization.json.*.tmp")) == []


def test_publication_failure_cleans_temporary_file_and_preserves_existing_file(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    writer = EvidenceWriter("PROJECT-001", tmp_path)
    writer.write_json("04_existing.json", {"version": 1})
    monkeypatch.setattr(evidence.os, "link", lambda *args: (_ for _ in ()).throw(OSError("link failed")))

    with pytest.raises(EvidenceWriteError, match="Could not write evidence file"):
        writer.write_json("04_existing.json", {"version": 2})

    assert load_json(writer.run_dir / "04_existing.json") == {"version": 1}
    assert list(writer.run_dir.glob(".04_existing.json.*.tmp")) == []


def test_directory_creation_failure_is_converted_to_evidence_error(
    tmp_path: Path,
) -> None:
    root_file = tmp_path / "not-a-directory"
    root_file.write_text("file", encoding="utf-8")

    with pytest.raises(EvidenceWriteError, match="Could not create evidence run folder"):
        EvidenceWriter("PROJECT-001", root_file)


def test_notion_response_sanitization_is_recursive_and_preserves_public_sources(
    tmp_path: Path,
) -> None:
    writer = EvidenceWriter("PROJECT-001", tmp_path)
    response = {
        "object": "page",
        "id": "private-page-id",
        "url": "https://app.notion.com/private-page",
        "nested": {
            "database_id": "private-database-id",
            "public_url": "https://www.sony.com/manual.pdf",
            "description": "See https://www.sony.com/support/manual.pdf",
        },
        "items": [{"request_id": "private-request-id"}, "https://notion.site/private"],
    }

    writer.write_notion_response(response)
    saved = load_json(writer.run_dir / "05_notion_response.json")

    assert saved["id"] == "<REDACTED_NOTION_IDENTIFIER>"
    assert saved["url"] == "<REDACTED_NOTION_URL>"
    assert saved["nested"]["database_id"] == "<REDACTED_NOTION_IDENTIFIER>"
    assert saved["nested"]["public_url"] == "https://www.sony.com/manual.pdf"
    assert saved["nested"]["description"] == "See https://www.sony.com/support/manual.pdf"
    assert saved["items"][0]["request_id"] == "<REDACTED_NOTION_IDENTIFIER>"
    assert saved["items"][1] == "<REDACTED_NOTION_URL>"


def test_notion_sanitization_does_not_mutate_original_response(tmp_path: Path) -> None:
    writer = EvidenceWriter("PROJECT-001", tmp_path)
    response = {
        "id": "private-page-id",
        "url": "https://api.notion.com/v1/pages/private",
        "values": [{"id": "nested-id"}],
    }
    original = json.loads(json.dumps(response))

    writer.write_notion_response(response)

    assert response == original


@pytest.mark.parametrize(
    ("message", "expected"),
    [
        (
            "Bearer secret-value at /Users/test/private.json",
            "Bearer <REDACTED> at <REDACTED_PATH>",
        ),
        (
            "sk-test_key-123 ntn_test-token-456 https://private.example/error",
            "<REDACTED_API_KEY> <REDACTED_NOTION_TOKEN> <REDACTED_URL>",
        ),
        (
            "request failed with 12345678-1234-1234-1234-123456789abc",
            "request failed with <REDACTED_NOTION_IDENTIFIER>",
        ),
    ],
)
def test_error_message_sanitization_redacts_supported_patterns(
    message: str, expected: str
) -> None:
    assert sanitize_error_message(RuntimeError(message)) == expected


def test_error_sanitization_is_not_used_implicitly_by_write_summary(tmp_path: Path) -> None:
    writer = EvidenceWriter("PROJECT-001", tmp_path)
    raw_error = "Bearer synthetic-token"

    writer.write_summary(
        status="failed",
        project_id="PROJECT-001",
        started_at="2026-12-16T12:00:00Z",
        last_completed_stage="input_validation",
        error=raw_error,
    )

    summary = load_json(writer.run_dir / "06_run_summary.json")
    assert summary["error"] == raw_error
    assert sanitize_error_message(RuntimeError(raw_error)) != raw_error


def test_summary_preserves_states_metrics_nulls_zero_and_timestamps(tmp_path: Path) -> None:
    writer = EvidenceWriter("PROJECT-001", tmp_path)
    metrics = {
        "input_tokens": 0,
        "output_tokens": None,
        "openai_call_duration_seconds": 0.0,
        "notion_delivery_duration_seconds": None,
    }

    writer.write_summary(
        status="failed",
        project_id="PROJECT-001",
        started_at="2026-12-16T12:00:00Z",
        last_completed_stage="llm_response_validation",
        request_state="response_content_unavailable",
        metrics=metrics,
        error="safe error",
    )

    summary = load_json(writer.run_dir / "06_run_summary.json")
    assert summary["status"] == "failed"
    assert summary["project_id"] == "PROJECT-001"
    assert summary["last_completed_stage"] == "llm_response_validation"
    assert summary["request_state"] == "response_content_unavailable"
    assert summary["metrics"] == metrics
    assert summary["metrics"]["input_tokens"] == 0
    assert summary["metrics"]["output_tokens"] is None
    datetime.fromisoformat(summary["started_at"].replace("Z", "+00:00"))
    datetime.fromisoformat(summary["finished_at"].replace("Z", "+00:00"))


def test_success_summary_omits_optional_error_and_preserves_metrics(tmp_path: Path) -> None:
    writer = EvidenceWriter("PROJECT-001", tmp_path)
    metrics = {"total_workflow_duration_seconds": 1.25}

    writer.write_summary(
        status="success",
        project_id="PROJECT-001",
        started_at="2026-12-16T12:00:00Z",
        last_completed_stage="notion_delivery",
        request_state="response_received",
        metrics=metrics,
    )

    summary = load_json(writer.run_dir / "06_run_summary.json")
    assert summary["status"] == "success"
    assert summary["metrics"] == metrics
    assert "error" not in summary
