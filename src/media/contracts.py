"""Strict Pydantic contracts for the standalone media production extension."""

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, StrictInt, StrictStr, field_validator


def _non_empty(value: str) -> str:
    if not value.strip():
        raise ValueError("must not be empty")
    return value


def _sha256(value: str | None) -> str | None:
    if value is not None and (len(value) != 64 or any(c not in "0123456789abcdef" for c in value)):
        raise ValueError("must be a lowercase SHA-256 hexadecimal digest")
    return value


class PresenterIdentity(BaseModel):
    """Reusable presenter continuity description."""

    model_config = ConfigDict(extra="forbid", strict=True)

    identity: StrictStr
    appearance: StrictStr
    clothing: StrictStr

    _validate_text = field_validator("identity", "appearance", "clothing")(_non_empty)


class VisualIdentity(BaseModel):
    """Shared visual language applied to every scene illustration."""

    model_config = ConfigDict(extra="forbid", strict=True)

    illustration_style: StrictStr
    presenter: PresenterIdentity
    camera: StrictStr
    environment: StrictStr
    lighting: StrictStr
    colour_palette: list[StrictStr] = Field(min_length=1)
    aspect_ratio: Literal["16:9"]
    consistency_requirements: list[StrictStr] = Field(min_length=1)
    negative_constraints: list[StrictStr] = Field(min_length=1)

    _validate_text = field_validator(
        "illustration_style", "camera", "environment", "lighting"
    )(_non_empty)

    @field_validator("colour_palette", "consistency_requirements", "negative_constraints")
    @classmethod
    def validate_list_text(cls, values: list[str]) -> list[str]:
        if any(not value.strip() for value in values):
            raise ValueError("items must not be empty")
        return values


class ImagePrompt(BaseModel):
    """One deterministic scene prompt and its optional provider prompt."""

    model_config = ConfigDict(extra="forbid", strict=True)

    scene_number: StrictInt = Field(gt=0)
    scene_title: StrictStr
    duration_seconds: StrictInt = Field(gt=0)
    shot_type: StrictStr
    visual_direction: StrictStr
    planned_prompt: StrictStr
    generation_prompt: StrictStr | None = None

    _validate_text = field_validator(
        "scene_title", "shot_type", "visual_direction", "planned_prompt"
    )(_non_empty)


class ProjectImagePromptCollection(BaseModel):
    """All deterministic prompts for one validated storyboard."""

    model_config = ConfigDict(extra="forbid", strict=True)

    project_id: StrictStr
    input_record_sha256: StrictStr
    prompts: list[ImagePrompt] = Field(min_length=1)

    _validate_project = field_validator("project_id")(_non_empty)
    _validate_hash = field_validator("input_record_sha256")(_sha256)

    @field_validator("prompts")
    @classmethod
    def validate_scene_order(cls, prompts: list[ImagePrompt]) -> list[ImagePrompt]:
        expected = 1
        for prompt in prompts:
            if prompt.scene_number != expected:
                raise ValueError("prompts must be sequential and start at scene 1")
            expected += 1
        return prompts


class AssetEntry(BaseModel):
    """One scene-to-image mapping in a future visual asset manifest."""

    model_config = ConfigDict(extra="forbid", strict=True)

    scene_number: StrictInt = Field(gt=0)
    path: StrictStr
    provider: StrictStr
    provenance: StrictStr
    planned_prompt: StrictStr
    generation_prompt: StrictStr | None = None
    sha256: StrictStr | None = None
    width: StrictInt = Field(gt=0)
    height: StrictInt = Field(gt=0)
    mime_type: Literal["image/png", "image/jpeg"]

    _validate_text = field_validator(
        "path", "provider", "provenance", "planned_prompt"
    )(_non_empty)
    _validate_hash = field_validator("sha256")(_sha256)


class ImageGenerationSettings(BaseModel):
    """Settings that identify one image-generation configuration."""

    model_config = ConfigDict(extra="forbid", strict=True)

    model: StrictStr
    quality: Literal["low", "medium", "high", "xhigh", "max"]
    size: StrictStr
    output_format: Literal["png", "webp", "jpeg"]
    n: StrictInt = Field(ge=1, le=1)
    timeout_seconds: StrictInt = Field(gt=0)
    max_retries: StrictInt = Field(ge=0, le=0)

    _validate_model = field_validator("model", "size")(_non_empty)


class VisualAssetManifest(BaseModel):
    """Manifest linking exactly one future image asset to each scene."""

    model_config = ConfigDict(extra="forbid", strict=True)

    project_id: StrictStr
    storyboard_sha256: StrictStr
    assets: list[AssetEntry] = Field(min_length=1)
    generation_settings: ImageGenerationSettings | None = None

    _validate_project = field_validator("project_id")(_non_empty)
    _validate_hash = field_validator("storyboard_sha256")(_sha256)

    @field_validator("assets")
    @classmethod
    def validate_unique_scene_mappings(cls, assets: list[AssetEntry]) -> list[AssetEntry]:
        scene_numbers = [asset.scene_number for asset in assets]
        paths = [asset.path for asset in assets]
        if len(scene_numbers) != len(set(scene_numbers)):
            raise ValueError("asset scene numbers must be unique")
        if len(paths) != len(set(paths)):
            raise ValueError("asset paths must be unique")
        return assets
