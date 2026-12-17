"""Deterministic image-prompt construction from a validated final record."""

import hashlib
import json
from pathlib import Path
from typing import Any

from ..output_validation import FinalOutputRecord
from .contracts import ImagePrompt, ProjectImagePromptCollection, VisualIdentity


def load_final_output_record(path: str | Path) -> tuple[FinalOutputRecord, str]:
    """Load and validate a FinalOutputRecord, returning its raw-file SHA-256."""

    record_path = Path(path)
    raw = record_path.read_bytes()
    record = FinalOutputRecord.model_validate(json.loads(raw.decode("utf-8")))
    return record, hashlib.sha256(raw).hexdigest()


def _identity_block(identity: VisualIdentity) -> str:
    presenter = identity.presenter
    palette = ", ".join(identity.colour_palette)
    consistency = "; ".join(identity.consistency_requirements)
    negatives = "; ".join(identity.negative_constraints)
    return (
        f"Illustration style: {identity.illustration_style}. "
        f"Presenter: {presenter.identity}; {presenter.appearance}; {presenter.clothing}. "
        f"Camera: {identity.camera}. Environment: {identity.environment}. "
        f"Lighting: {identity.lighting}. Colour palette: {palette}. "
        f"Aspect ratio: {identity.aspect_ratio}. "
        f"Continuity: {consistency}. "
        f"Do not include: {negatives}."
    )


def build_project_image_prompts(
    record: FinalOutputRecord,
    identity: VisualIdentity,
    input_record_sha256: str,
) -> ProjectImagePromptCollection:
    """Build one stable prompt per scene without changing storyboard content."""

    identity_block = _identity_block(identity)
    prompts: list[ImagePrompt] = []
    for scene in record.scenes:
        planned_prompt = (
            f"{identity_block} Scene {scene.scene_number}: {scene.scene_title}. "
            f"Shot type: {scene.shot_type}. Duration: {scene.duration_seconds} seconds. "
            f"Scene direction (preserve verbatim): {scene.visual_direction} "
            "Create one clean individual illustration for this scene, with no embedded "
            "captions, narration, borders or storyboard labels. Do not add text."
        )
        prompts.append(
            ImagePrompt(
                scene_number=scene.scene_number,
                scene_title=scene.scene_title,
                duration_seconds=scene.duration_seconds,
                shot_type=scene.shot_type,
                visual_direction=scene.visual_direction,
                planned_prompt=planned_prompt,
                generation_prompt=None,
            )
        )
    return ProjectImagePromptCollection(
        project_id=record.project_id,
        input_record_sha256=input_record_sha256,
        prompts=prompts,
    )


def build_project_image_prompts_from_files(
    record_path: str | Path,
    identity_path: str | Path,
) -> ProjectImagePromptCollection:
    """Load project inputs and build the reproducible prompt collection."""

    record, digest = load_final_output_record(record_path)
    identity = VisualIdentity.model_validate_json(Path(identity_path).read_text(encoding="utf-8"))
    return build_project_image_prompts(record, identity, digest)


def write_project_image_prompts(
    record_path: str | Path,
    identity_path: str | Path,
    output_path: str | Path,
) -> ProjectImagePromptCollection:
    """Generate and write the prompt artifact as canonical indented JSON."""

    collection = build_project_image_prompts_from_files(record_path, identity_path)
    Path(output_path).write_text(
        collection.model_dump_json(indent=2), encoding="utf-8"
    )
    return collection


if __name__ == "__main__":
    import argparse

    parser = argparse.ArgumentParser(description="Build deterministic scene image prompts.")
    parser.add_argument("record", help="Validated FinalOutputRecord JSON")
    parser.add_argument("identity", help="Visual identity JSON")
    parser.add_argument("output", help="Prompt collection JSON")
    args = parser.parse_args()
    write_project_image_prompts(args.record, args.identity, args.output)
