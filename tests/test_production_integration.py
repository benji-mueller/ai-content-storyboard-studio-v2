"""Offline integration tests for selectable production validation and correction."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from src import integration
from src.input_validation import load_input_file
from src.output_validation import StoryboardResponse
from src.production_validation import INITIAL_PRODUCTION_PROFILE


PROJECT_ROOT = Path(__file__).resolve().parents[1]
INPUT_PATH = PROJECT_ROOT / "examples" / "input_valid.json"
RESPONSE_PATH = PROJECT_ROOT / "examples" / "llm_response.json"


def valid_input():
    return load_input_file(INPUT_PATH)


def run_directory(root: Path) -> Path:
    directories = [path for path in root.iterdir() if path.is_dir()]
    assert len(directories) == 1
    return directories[0]


def read_evidence(root: Path, filename: str) -> object:
    return json.loads((run_directory(root) / filename).read_text(encoding="utf-8"))


class FakeNotion:
    def __init__(self, *, duplicate: bool = False) -> None:
        self.duplicate = duplicate
        self.created_records: list[dict] = []
        self.project_queries: list[str] = []

    def project_exists(self, project_id: str) -> bool:
        self.project_queries.append(project_id)
        return self.duplicate

    def create_storyboard(self, record: dict) -> dict:
        self.created_records.append(record)
        return {"object": "page", "id": "synthetic-page", "url": "https://notion.so/synthetic"}


def make_storyboard(words_per_scene: int = 10) -> StoryboardResponse:
    source_data = json.loads(RESPONSE_PATH.read_text(encoding="utf-8"))
    scenes = source_data["scenes"]
    scenes = [dict(scene) for scene in scenes]
    scenes.append(dict(scenes[-1]))
    narr = " ".join(f"word{index}" for index in range(words_per_scene))
    for index, scene in enumerate(scenes, start=1):
        scene["scene_number"] = index
        scene["duration_seconds"] = 10
        scene["narration"] = narr
    return StoryboardResponse.model_validate(
        {
            "status": "success",
            "title": source_data["title"],
            "scenes": scenes,
            "warnings": [],
        }
    )


def test_selected_profile_initial_pass_delivers_and_persists_warning(tmp_path: Path) -> None:
    notion = FakeNotion()
    initial = make_storyboard()

    result = integration.run_integration(
        INPUT_PATH,
        notion_client_factory=lambda: notion,
        storyboard_generator=lambda input_data: initial,
        evidence_root=tmp_path,
        production_profile="beginner_60s",
        progress=lambda message: None,
    )

    assert result["object"] == "page"
    assert len(notion.created_records) == 1
    profile = read_evidence(tmp_path, "07_production_profile.json")
    assert profile["name"] == "beginner_60s"
    attempts = read_evidence(tmp_path, "08_production_attempts.json")
    assert attempts["accepted"] is True
    assert attempts["correction_attempts_used"] == 0
    assert attempts["attempts"][0]["production_validation"]["warnings"]
    assert attempts["revision_requests"] == []


def test_successful_automatic_correction_delivers_and_preserves_metadata(tmp_path: Path) -> None:
    notion = FakeNotion()
    requests = []

    def revision(request):
        requests.append(request)
        request.source["source_id"] = "MUTATED COPY"
        request.creative_brief["learning_objective"] = "MUTATED COPY"
        return make_storyboard()

    integration.run_integration(
        INPUT_PATH,
        notion_client_factory=lambda: notion,
        storyboard_generator=lambda input_data: make_storyboard(18),
        revision_function=revision,
        evidence_root=tmp_path,
        production_profile="beginner_60s",
        progress=lambda message: None,
    )

    assert len(requests) == 1
    assert requests[0].source["source_id"] == "MUTATED COPY"
    saved_request = read_evidence(tmp_path, "08_production_attempts.json")["revision_requests"][0]
    assert saved_request["source"]["source_id"] == "SONY-001"
    assert saved_request["production_profile"]["required_scene_count"] == 6
    assert notion.created_records[0]["source_id"] == valid_input().source.source_id
    assert notion.created_records[0]["learning_objective"] == valid_input().creative_brief.learning_objective


def test_successful_second_correction_delivers(tmp_path: Path) -> None:
    notion = FakeNotion()
    calls = 0

    def revision(request):
        nonlocal calls
        calls += 1
        return make_storyboard(18) if calls == 1 else make_storyboard()

    integration.run_integration(
        INPUT_PATH,
        notion_client_factory=lambda: notion,
        storyboard_generator=lambda input_data: make_storyboard(18),
        revision_function=revision,
        evidence_root=tmp_path,
        production_profile="beginner_60s",
        progress=lambda message: None,
    )

    assert calls == 2
    attempts = read_evidence(tmp_path, "08_production_attempts.json")
    assert attempts["correction_attempts_used"] == 2
    assert [attempt["attempt_number"] for attempt in attempts["attempts"]] == [0, 1, 2]
    assert attempts["attempts"][-1]["accepted"] is True
    assert len(notion.created_records) == 1


@pytest.mark.parametrize(
    ("revision_mode", "termination"),
    [("fail", "maximum_correction_attempts_reached"), ("invalid", "revised_structural_validation_failed"), ("exception", "revision_function_exception")],
)
def test_failed_correction_blocks_delivery_and_persists_attempts(
    tmp_path: Path, revision_mode: str, termination: str
) -> None:
    notion = FakeNotion()
    invalid = make_storyboard().model_dump()
    invalid["scenes"][0]["source_quote"] = "not an exact source quote"
    calls = 0

    def revision(request):
        nonlocal calls
        calls += 1
        if revision_mode == "fail":
            return make_storyboard(18)
        if revision_mode == "invalid":
            return invalid
        raise RuntimeError("synthetic revision failure")

    with pytest.raises(integration.IntegrationError, match="Production correction failed"):
        integration.run_integration(
            INPUT_PATH,
            notion_client_factory=lambda: notion,
            storyboard_generator=lambda input_data: make_storyboard(18),
            revision_function=revision,
            evidence_root=tmp_path,
            production_profile="beginner_60s",
            progress=lambda message: None,
        )

    attempts = read_evidence(tmp_path, "08_production_attempts.json")
    assert attempts["accepted"] is False
    assert attempts["termination_reason"] == termination
    assert notion.created_records == []
    assert not (run_directory(tmp_path) / "04_output_record.json").exists()
    assert calls == (2 if revision_mode == "fail" else 1)


def test_profile_duration_mismatch_stops_before_notion_and_llm(tmp_path: Path) -> None:
    data = json.loads(INPUT_PATH.read_text(encoding="utf-8"))
    data["creative_brief"]["duration_seconds"] = 30
    input_path = tmp_path / "duration_30.json"
    input_path.write_text(json.dumps(data), encoding="utf-8")
    notion_calls = []
    llm_calls = []

    def should_not_initialize():
        notion_calls.append(True)
        raise AssertionError("Notion must not initialize for incompatible profile")

    def should_not_generate(input_data):
        llm_calls.append(True)
        raise AssertionError("LLM must not run for incompatible profile")

    with pytest.raises(integration.IntegrationError, match="Production profile validation failed"):
        integration.run_integration(
            input_path,
            notion_client_factory=should_not_initialize,
            storyboard_generator=should_not_generate,
            evidence_root=tmp_path / "runs",
            production_profile="beginner_60s",
            progress=lambda message: None,
        )

    assert notion_calls == []
    assert llm_calls == []
    profile = read_evidence(tmp_path / "runs", "07_production_profile.json")
    assert profile["valid"] is False


def test_duplicate_protection_remains_before_llm_with_profile(tmp_path: Path) -> None:
    notion = FakeNotion(duplicate=True)
    llm_calls = []

    def should_not_generate(input_data):
        llm_calls.append(True)
        raise AssertionError("LLM must not run for duplicate project")

    with pytest.raises(integration.IntegrationError, match="Duplicate assignment rejected"):
        integration.run_integration(
            INPUT_PATH,
            notion_client_factory=lambda: notion,
            storyboard_generator=should_not_generate,
            evidence_root=tmp_path,
            production_profile="beginner_60s",
            progress=lambda message: None,
        )

    assert llm_calls == []
    assert notion.created_records == []


def test_cli_profile_selection_and_dry_run_make_no_external_calls(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setattr("sys.argv", ["integration", str(INPUT_PATH), "--production-profile", "beginner_60s", "--dry-run"])
    assert integration.main() == 0
    output = json.loads(capsys.readouterr().out)
    assert output["dry_run"] is True
    assert output["production_profile"]["name"] == "beginner_60s"
    assert output["request"]["response_format"] == "StoryboardResponse"


def test_cli_rejects_unknown_profile(monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    monkeypatch.setattr("sys.argv", ["integration", str(INPUT_PATH), "--production-profile", "unknown", "--dry-run"])
    assert integration.main() == 1
    assert "unknown production profile" in capsys.readouterr().err


def test_targeted_strategy_delivers_with_minimal_replacements(tmp_path: Path) -> None:
    notion = FakeNotion()
    calls = []

    def revision(request):
        calls.append(request)
        return {
            "replacements": [
                {"scene_number": number, "narration": "one two three four five six seven eight nine ten"}
                for number in request.target_scene_numbers
            ]
        }

    integration.run_integration(
        INPUT_PATH,
        notion_client_factory=lambda: notion,
        storyboard_generator=lambda input_data: make_storyboard(18),
        revision_function=revision,
        evidence_root=tmp_path,
        production_profile="beginner_60s",
        correction_strategy="targeted_narration",
        progress=lambda message: None,
    )

    assert len(calls) == 1
    assert len(notion.created_records) == 1
    attempts = read_evidence(tmp_path, "08_production_attempts.json")
    assert attempts["correction_strategy"] == "targeted_narration"
    assert attempts["attempts"][-1]["merge_result"]["status"] == "merged"
    assert attempts["attempts"][-1]["production_validation"]["passed"] is True


def test_targeted_strategy_requires_profile(tmp_path: Path) -> None:
    with pytest.raises(integration.IntegrationError, match="requires an active production profile"):
        integration.run_integration(
            INPUT_PATH,
            notion_client_factory=lambda: FakeNotion(),
            storyboard_generator=lambda input_data: make_storyboard(),
            evidence_root=tmp_path,
            correction_strategy="targeted_narration",
            progress=lambda message: None,
        )


def test_cli_rejects_targeted_strategy_without_profile(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setattr("sys.argv", ["integration", str(INPUT_PATH), "--correction-strategy", "targeted_narration", "--dry-run"])
    assert integration.main() == 1
    assert "requires an active production profile" in capsys.readouterr().err


def test_profile_is_not_implicitly_applied() -> None:
    assert INITIAL_PRODUCTION_PROFILE.required_scene_count == 6
