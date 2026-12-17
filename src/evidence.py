"""Write sanitized, per-run integration evidence."""

import json
import os
import re
from datetime import datetime, timezone
from pathlib import Path
from typing import Any
from uuid import uuid4


class EvidenceWriteError(Exception):
    """Raised when integration evidence cannot be written."""


def _is_safe_filename(filename: str) -> bool:
    """Return whether a filename is a simple file within the run directory."""

    if not isinstance(filename, str) or not filename:
        return False
    if filename in {".", ".."}:
        return False
    if "/" in filename or "\\" in filename:
        return False
    if Path(filename).is_absolute():
        return False
    if re.match(r"^[A-Za-z]:", filename):
        return False
    return re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]*", filename) is not None


def _safe_project_component(project_id: str | None) -> str:
    value = project_id or "unknown"
    value = re.sub(r"[^A-Za-z0-9._-]+", "_", value).strip("._")
    return value[:80] or "unknown"


def _timestamp() -> str:
    return datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")


def _sanitize_notion_response(value: Any, key: str | None = None) -> Any:
    """Remove private Notion identifiers and URLs while preserving other data."""

    identifier_keys = {
        "id",
        "request_id",
        "data_source_id",
        "database_id",
        "public_url",
        "url",
    }
    if key in identifier_keys:
        if value is None:
            return None
        if key in {"url", "public_url"}:
            return (
                "<REDACTED_NOTION_URL>"
                if isinstance(value, str) and _is_private_notion_url(value)
                else value
            )
        return "<REDACTED_NOTION_IDENTIFIER>"
    if isinstance(value, dict):
        return {
            child_key: _sanitize_notion_response(child_value, child_key)
            for child_key, child_value in value.items()
        }
    if isinstance(value, list):
        return [_sanitize_notion_response(item, key) for item in value]
    if isinstance(value, str) and _is_private_notion_url(value):
        return "<REDACTED_NOTION_URL>"
    return value


def _is_private_notion_url(value: str) -> bool:
    return bool(
        re.match(
            r"^https?://(?:[^/]+\.)?(?:notion\.com|notion\.so|notion\.site)(?:/|$)",
            value,
            flags=re.IGNORECASE,
        )
    )


def sanitize_error_message(error: Exception) -> str:
    """Keep failure summaries useful without exposing secrets, IDs or local paths."""

    message = str(error)
    message = re.sub(r"Bearer\s+\S+", "Bearer <REDACTED>", message, flags=re.IGNORECASE)
    message = re.sub(r"\bsk-[A-Za-z0-9_-]+", "<REDACTED_API_KEY>", message)
    message = re.sub(
        r"\b(?:secret|ntn)_[A-Za-z0-9_-]+",
        "<REDACTED_NOTION_TOKEN>",
        message,
        flags=re.IGNORECASE,
    )
    message = re.sub(
        r"[A-Za-z]:\\[^\s]+|/(?:Users|private|tmp|var|home)/[^\s]+",
        "<REDACTED_PATH>",
        message,
    )
    message = re.sub(
        r"\b[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}\b",
        "<REDACTED_NOTION_IDENTIFIER>",
        message,
    )
    message = re.sub(r"https?://[^\s]+", "<REDACTED_URL>", message)
    return message


class EvidenceWriter:
    """Create one unique folder and write evidence files without overwriting."""

    def __init__(self, project_id: str | None, root: str | Path = "evidence/runs") -> None:
        root_path = Path(root)
        folder_name = (
            f"{_safe_project_component(project_id)}-"
            f"{datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%S%fZ')}-"
            f"{uuid4().hex[:8]}"
        )
        self.run_dir = root_path / folder_name
        try:
            self.run_dir.mkdir(parents=True, exist_ok=False)
        except OSError as error:
            raise EvidenceWriteError(
                f"Could not create evidence run folder: {type(error).__name__}"
            ) from error

    @property
    def run_path(self) -> str:
        return str(self.run_dir)

    def has_file(self, filename: str) -> bool:
        if not _is_safe_filename(filename):
            return False
        return (self.run_dir / filename).exists()

    def write_json(self, filename: str, value: Any) -> Path:
        """Serialize and publish one JSON file without overwriting evidence."""

        if not _is_safe_filename(filename):
            raise EvidenceWriteError("Unsafe evidence filename")

        path = self.run_dir / filename
        temporary_path = self.run_dir / f".{filename}.{uuid4().hex}.tmp"
        try:
            serialized = json.dumps(
                value,
                indent=2,
                ensure_ascii=False,
                default=str,
            ) + "\n"
            with temporary_path.open("x", encoding="utf-8") as output_file:
                output_file.write(serialized)
                output_file.flush()
            # A hard link creates the final name exclusively and never replaces it.
            os.link(temporary_path, path)
        except OSError as error:
            raise EvidenceWriteError(
                f"Could not write evidence file {filename}: {type(error).__name__}"
            ) from error
        except (TypeError, ValueError, OverflowError) as error:
            raise EvidenceWriteError(
                f"Could not serialize evidence file {filename}: {type(error).__name__}"
            ) from error
        finally:
            try:
                temporary_path.unlink()
            except FileNotFoundError:
                pass
            except OSError:
                # The final artifact, if published, remains valid; cleanup is best effort.
                pass
        return path

    def write_notion_response(self, response: dict[str, Any]) -> Path:
        return self.write_json("05_notion_response.json", _sanitize_notion_response(response))

    def write_summary(
        self,
        *,
        status: str,
        project_id: str | None,
        started_at: str,
        last_completed_stage: str,
        request_state: str | None = None,
        metrics: dict[str, Any] | None = None,
        error: str | None = None,
    ) -> Path:
        summary = {
            "status": status,
            "project_id": project_id,
            "started_at": started_at,
            "finished_at": _timestamp(),
            "last_completed_stage": last_completed_stage,
        }
        if request_state is not None:
            summary["request_state"] = request_state
        if metrics is not None:
            summary["metrics"] = metrics
        if error:
            summary["error"] = error
        return self.write_json("06_run_summary.json", summary)
