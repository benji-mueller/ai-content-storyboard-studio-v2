"""Generate permanent, simulated failure evidence for the integration workflow.

This script uses synthetic inputs and local fakes.  It never loads ``.env`` and
never sends an HTTP request.  The JSON evidence is written by the application
through ``run_integration`` and ``EvidenceWriter``.
"""

from __future__ import annotations

import copy
import hashlib
import json
import os
import sys
import tempfile
from pathlib import Path
from types import SimpleNamespace
from typing import Any, Callable

import httpx2
from openai import APIResponseValidationError
from pydantic import ValidationError

# Make ``python scripts/generate_failure_evidence.py`` work from the project
# root without requiring installation as a package.
if str(Path(__file__).resolve().parents[1]) not in sys.path:
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from src import integration, llm_transform
from src.input_validation import load_input_file
from src.notion_client import NotionClientError
from src.output_validation import StoryboardResponse


PROJECT_ROOT = Path(__file__).resolve().parents[1]
INPUT_FIXTURE = PROJECT_ROOT / "examples" / "input_valid.json"
RESPONSE_FIXTURE = PROJECT_ROOT / "examples" / "llm_response.json"
EVIDENCE_ROOT = PROJECT_ROOT / "evidence" / "simulated_runs"


class RawResponse:
    """Small parsed-response stand-in used to simulate missing fields."""

    def __init__(self, data: dict[str, Any]) -> None:
        self.data = data

    def model_dump(self) -> dict[str, Any]:
        return copy.deepcopy(self.data)


class FakeCompletions:
    def __init__(self, result: object) -> None:
        self.result = result

    def parse(self, **kwargs: Any) -> object:
        if isinstance(self.result, BaseException):
            raise self.result
        return self.result


class FakeOpenAI:
    """Local OpenAI SDK boundary with no network behavior."""

    result: object = None

    def __init__(self, **kwargs: Any) -> None:
        self.chat = SimpleNamespace(
            completions=FakeCompletions(type(self).result)
        )


class FakeNotion:
    """Local destination boundary used for the simulated API failure."""

    def project_exists(self, project_id: str) -> bool:
        return False

    def create_storyboard(self, record: dict[str, Any]) -> object:
        raise NotionClientError("Simulated Notion delivery API failure")


def _json(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8"))


def _fixture_response() -> StoryboardResponse:
    return StoryboardResponse.model_validate(_json(RESPONSE_FIXTURE))


def _sdk_completion(response: StoryboardResponse) -> SimpleNamespace:
    message = SimpleNamespace(
        content=response.model_dump_json(),
        parsed=response,
        refusal=None,
    )
    choice = SimpleNamespace(message=message, finish_reason="stop")
    usage = SimpleNamespace(prompt_tokens=10, completion_tokens=20, total_tokens=30)
    return SimpleNamespace(
        model="simulated-gpt-model",
        usage=usage,
        choices=[choice],
    )


def _malformed_response_error() -> APIResponseValidationError:
    response = httpx2.Response(
        200,
        request=httpx2.Request("POST", "https://api.openai.com"),
        content=b"{invalid json",
    )
    return APIResponseValidationError(response, {"choices": []})


def _configure_fake_openai(result: object) -> tuple[Any, Any, Any]:
    original_openai = llm_transform.OpenAI
    original_load_dotenv = llm_transform.load_dotenv
    old_environment = {
        name: os.environ.get(name)
        for name in ("OPENAI_API_KEY", "OPENAI_MODEL")
    }
    FakeOpenAI.result = result
    llm_transform.OpenAI = FakeOpenAI
    llm_transform.load_dotenv = lambda **kwargs: False
    os.environ["OPENAI_API_KEY"] = "synthetic-openai-key"
    os.environ["OPENAI_MODEL"] = "simulated-gpt-model"
    return original_openai, original_load_dotenv, old_environment


def _restore_fake_openai(original_openai: Any, original_load_dotenv: Any, old_environment: dict[str, str | None]) -> None:
    llm_transform.OpenAI = original_openai
    llm_transform.load_dotenv = original_load_dotenv
    for name, value in old_environment.items():
        if value is None:
            os.environ.pop(name, None)
        else:
            os.environ[name] = value


def _callback_generator(response: object) -> Callable[..., object]:
    """Return a generator that exercises the integration callbacks."""

    def generate(
        input_data: object,
        *,
        on_request: Callable[[dict[str, Any]], None] | None = None,
        on_response: Callable[[dict[str, Any]], None] | None = None,
        on_state: Callable[[str], None] | None = None,
        on_metrics: Callable[[dict[str, Any]], None] | None = None,
    ) -> object:
        if on_state:
            on_state("request_prepared")
        if on_request:
            on_request(
                {
                    "model": "simulated-gpt-model",
                    "messages": [
                        {"role": "system", "content": "simulated system prompt"},
                        {"role": "user", "content": "simulated user input"},
                    ],
                    "response_format": {"name": "StoryboardResponse"},
                }
            )
        if on_state:
            on_state("api_call_attempted")
            on_state("response_received")
        if on_metrics:
            on_metrics(
                {
                    "requested_model": "simulated-gpt-model",
                    "actual_returned_model": "simulated-gpt-model",
                    "input_tokens": None,
                    "output_tokens": None,
                    "total_tokens": None,
                    "openai_call_duration_seconds": 0.0,
                }
            )
        if on_response:
            content = response.model_dump_json() if isinstance(response, StoryboardResponse) else json.dumps(response.data)
            on_response(
                {
                    "available": True,
                    "requested_model": "simulated-gpt-model",
                    "model": "simulated-gpt-model",
                    "finish_reason": "stop",
                    "content": content,
                    "usage": {
                        "input_tokens": None,
                        "output_tokens": None,
                        "total_tokens": None,
                    },
                }
            )
        return response

    return generate


def _snapshot_historical_evidence() -> dict[str, str]:
    """Hash existing evidence outside the new simulated-runs directory."""

    snapshot: dict[str, str] = {}
    evidence_dir = PROJECT_ROOT / "evidence"
    for path in evidence_dir.rglob("*"):
        if not path.is_file() or EVIDENCE_ROOT in path.parents:
            continue
        snapshot[str(path.relative_to(PROJECT_ROOT))] = hashlib.sha256(path.read_bytes()).hexdigest()
    return snapshot


def _run_case(
    name: str,
    input_path: Path,
    *,
    expected_message: str,
    expected_files: set[str],
    forbidden_files: set[str],
    notion_factory: Callable[[], object],
    generator: Callable[..., object],
) -> Path:
    case_root = EVIDENCE_ROOT / name
    case_root.mkdir(parents=True, exist_ok=True)
    existing_directories = {
        path for path in case_root.iterdir() if path.is_dir()
    }
    try:
        integration.run_integration(
            input_path,
            notion_client_factory=notion_factory,
            storyboard_generator=generator,
            evidence_root=case_root,
            progress=lambda message: None,
        )
    except integration.IntegrationError as error:
        if expected_message not in str(error):
            raise RuntimeError(
                f"{name}: unexpected error: {error}"
            ) from error
    else:
        raise RuntimeError(f"{name}: expected the workflow to fail")

    run_directories = {
        path for path in case_root.iterdir() if path.is_dir()
    } - existing_directories
    if len(run_directories) != 1:
        raise RuntimeError(f"{name}: expected exactly one newly generated run directory")
    run_directory = next(iter(run_directories))
    files = {path.name for path in run_directory.iterdir()}
    if files != expected_files:
        raise RuntimeError(f"{name}: unexpected evidence files: {sorted(files)}")
    for filename in forbidden_files:
        if (run_directory / filename).exists():
            raise RuntimeError(f"{name}: forbidden artifact was created: {filename}")

    summary = _json(run_directory / "06_run_summary.json")
    if summary.get("status") != "failed":
        raise RuntimeError(f"{name}: summary did not record a failed run")
    return run_directory


def main() -> int:
    historical_before = _snapshot_historical_evidence()
    created: list[tuple[str, Path]] = []

    with tempfile.TemporaryDirectory(prefix="storyboard-failure-inputs-") as temporary:
        temporary_root = Path(temporary)
        valid_data = _json(INPUT_FIXTURE)

        missing_data = copy.deepcopy(valid_data)
        del missing_data["source"]["source_content"]
        missing_path = temporary_root / "missing_required_source_field.json"
        missing_path.write_text(json.dumps(missing_data), encoding="utf-8")
        created.append(
            (
                "01-missing-required-input",
                _run_case(
                    "01-missing-required-input",
                    missing_path,
                    expected_message="Input validation failed",
                    expected_files={"06_run_summary.json"},
                    forbidden_files={"01_input.json", "02_llm_request.json", "03_llm_response.json", "04_output_record.json", "05_notion_response.json"},
                    notion_factory=lambda: (_ for _ in ()).throw(AssertionError("Notion must not initialize")),
                    generator=lambda input_data: (_ for _ in ()).throw(AssertionError("LLM must not run")),
                ),
            )
        )

        invalid_type_data = copy.deepcopy(valid_data)
        invalid_type_data["creative_brief"]["duration_seconds"] = "60"
        invalid_type_path = temporary_root / "invalid_duration_type.json"
        invalid_type_path.write_text(json.dumps(invalid_type_data), encoding="utf-8")
        created.append(
            (
                "02-invalid-duration-type",
                _run_case(
                    "02-invalid-duration-type",
                    invalid_type_path,
                    expected_message="Input validation failed",
                    expected_files={"06_run_summary.json"},
                    forbidden_files={"01_input.json", "02_llm_request.json", "03_llm_response.json", "04_output_record.json", "05_notion_response.json"},
                    notion_factory=lambda: (_ for _ in ()).throw(AssertionError("Notion must not initialize")),
                    generator=lambda input_data: (_ for _ in ()).throw(AssertionError("LLM must not run")),
                ),
            )
        )

        original_openai, original_load_dotenv, old_environment = _configure_fake_openai(
            _malformed_response_error()
        )
        try:
            created.append(
                (
                    "03-invalid-llm-json",
                    _run_case(
                        "03-invalid-llm-json",
                        INPUT_FIXTURE,
                        expected_message="could not be parsed",
                        expected_files={"01_input.json", "02_llm_request.json", "03_llm_response.json", "06_run_summary.json"},
                        forbidden_files={"04_output_record.json", "05_notion_response.json"},
                        notion_factory=FakeNotion,
                        generator=integration.generate_storyboard,
                    ),
                )
            )
        finally:
            _restore_fake_openai(original_openai, original_load_dotenv, old_environment)

        missing_output = RawResponse(
            {"status": "success", "title": "Missing scenes", "warnings": []}
        )
        original_generator = integration.generate_storyboard
        integration.generate_storyboard = _callback_generator(missing_output)
        try:
            created.append(
                (
                    "04-missing-llm-field",
                    _run_case(
                        "04-missing-llm-field",
                        INPUT_FIXTURE,
                        expected_message="LLM response validation failed",
                        expected_files={"01_input.json", "02_llm_request.json", "03_llm_response.json", "06_run_summary.json"},
                        forbidden_files={"04_output_record.json", "05_notion_response.json"},
                        notion_factory=FakeNotion,
                        generator=integration.generate_storyboard,
                    ),
                )
            )
        finally:
            integration.generate_storyboard = original_generator

        original_openai, original_load_dotenv, old_environment = _configure_fake_openai(
            _sdk_completion(_fixture_response())
        )
        try:
            created.append(
                (
                    "05-notion-delivery-failure",
                    _run_case(
                        "05-notion-delivery-failure",
                        INPUT_FIXTURE,
                        expected_message="Notion delivery failed",
                        expected_files={"01_input.json", "02_llm_request.json", "03_llm_response.json", "04_output_record.json", "06_run_summary.json"},
                        forbidden_files={"05_notion_response.json"},
                        notion_factory=FakeNotion,
                        generator=integration.generate_storyboard,
                    ),
                )
            )
        finally:
            _restore_fake_openai(original_openai, original_load_dotenv, old_environment)

    historical_after = _snapshot_historical_evidence()
    if historical_before != historical_after:
        raise RuntimeError("Historical evidence changed unexpectedly")

    for name, directory in created:
        print(f"{name}: expected failure verified; evidence={directory}")
    print("All simulated failure demonstrations passed.")
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except (AssertionError, OSError, RuntimeError, ValidationError) as error:
        print(f"Failure demonstration check failed: {error}", file=sys.stderr)
        raise SystemExit(1) from error
