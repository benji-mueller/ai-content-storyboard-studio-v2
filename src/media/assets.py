"""Reusable validation for project-relative visual asset manifests."""

from __future__ import annotations

import hashlib
import json
import argparse
from pathlib import Path
from typing import Any

from PIL import Image, UnidentifiedImageError
from pydantic import ValidationError

from ..output_validation import FinalOutputRecord
from .contracts import VisualAssetManifest


ASPECT_RATIO = 16 / 9
ASPECT_RATIO_RELATIVE_TOLERANCE = 0.02
SUPPORTED_FORMATS = {"PNG": "image/png", "JPEG": "image/jpeg"}


class AssetValidationError(ValueError):
    """Raised when an asset manifest or referenced image is not usable."""


def sha256_file(path: str | Path) -> str:
    """Return the SHA-256 digest of a file without changing it."""

    digest = hashlib.sha256()
    with Path(path).open("rb") as file:
        for chunk in iter(lambda: file.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _load_manifest(manifest: VisualAssetManifest | dict[str, Any] | str | Path) -> VisualAssetManifest:
    if isinstance(manifest, VisualAssetManifest):
        return manifest
    if isinstance(manifest, (str, Path)):
        try:
            return VisualAssetManifest.model_validate_json(
                Path(manifest).read_text(encoding="utf-8")
            )
        except (OSError, json.JSONDecodeError, ValidationError) as error:
            raise AssetValidationError(f"invalid asset manifest: {type(error).__name__}") from error
    try:
        return VisualAssetManifest.model_validate(manifest)
    except ValidationError as error:
        raise AssetValidationError("invalid asset manifest") from error


def _load_storyboard(
    storyboard: FinalOutputRecord | str | Path,
) -> tuple[FinalOutputRecord, str]:
    if isinstance(storyboard, FinalOutputRecord):
        # Callers supplying a validated model must provide the matching hash separately.
        raise AssetValidationError(
            "a storyboard file path is required when validating input_record_sha256"
        )
    path = Path(storyboard)
    try:
        raw = path.read_bytes()
        record = FinalOutputRecord.model_validate(json.loads(raw.decode("utf-8")))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError, ValidationError) as error:
        raise AssetValidationError(f"invalid storyboard record: {type(error).__name__}") from error
    return record, hashlib.sha256(raw).hexdigest()


def _safe_asset_path(project_root: Path, asset_root: Path, relative_path: str) -> Path:
    candidate = Path(relative_path)
    if candidate.is_absolute() or ".." in candidate.parts:
        raise AssetValidationError(f"unsafe asset path: {relative_path}")
    resolved_asset_root = asset_root.resolve()
    resolved_path = (project_root / candidate).resolve()
    try:
        resolved_path.relative_to(resolved_asset_root)
    except ValueError as error:
        raise AssetValidationError(f"asset path escapes asset directory: {relative_path}") from error
    return resolved_path


def _validate_image(asset_path: Path, expected_mime: str, expected_width: int, expected_height: int, expected_hash: str | None) -> None:
    if not asset_path.is_file() or not asset_path.stat().st_mode & 0o444:
        raise AssetValidationError(f"asset is missing or unreadable: {asset_path}")
    try:
        with Image.open(asset_path) as image:
            image.load()
            actual_format = image.format
            actual_width, actual_height = image.size
    except (OSError, UnidentifiedImageError) as error:
        raise AssetValidationError(f"asset cannot be decoded: {asset_path}") from error
    actual_mime = SUPPORTED_FORMATS.get(actual_format or "")
    if actual_mime is None or actual_mime != expected_mime:
        raise AssetValidationError(
            f"asset format mismatch for {asset_path}: expected {expected_mime}, got {actual_format}"
        )
    if (actual_width, actual_height) != (expected_width, expected_height):
        raise AssetValidationError(
            f"asset dimensions mismatch for {asset_path}: expected "
            f"{expected_width}x{expected_height}, got {actual_width}x{actual_height}"
        )
    relative_error = abs((actual_width / actual_height) - ASPECT_RATIO) / ASPECT_RATIO
    if relative_error > ASPECT_RATIO_RELATIVE_TOLERANCE:
        raise AssetValidationError(f"asset aspect ratio is outside tolerance: {asset_path}")
    if expected_hash is None or sha256_file(asset_path) != expected_hash:
        raise AssetValidationError(f"asset SHA-256 mismatch: {asset_path}")


def validate_asset_manifest(
    manifest: VisualAssetManifest | dict[str, Any] | str | Path,
    storyboard: str | Path,
    project_root: str | Path,
) -> VisualAssetManifest:
    """Validate a manifest against a storyboard and its project asset directory.

    The storyboard is supplied as a file so its exact SHA-256 can be checked. The
    validator does not require a composite source and can validate any individual
    PNG or JPEG assets referenced by the manifest.
    """

    validated_manifest = _load_manifest(manifest)
    record, storyboard_hash = _load_storyboard(storyboard)
    project_path = Path(project_root).resolve()
    asset_root = project_path / "assets"
    if validated_manifest.project_id != record.project_id:
        raise AssetValidationError("manifest and storyboard project IDs do not match")
    if validated_manifest.storyboard_sha256 != storyboard_hash:
        raise AssetValidationError("manifest and storyboard SHA-256 values do not match")

    expected_scene_numbers = [scene.scene_number for scene in record.scenes]
    actual_scene_numbers = [asset.scene_number for asset in validated_manifest.assets]
    if actual_scene_numbers.count(0) or set(actual_scene_numbers) != set(expected_scene_numbers):
        raise AssetValidationError("manifest scene mappings are incomplete or unexpected")
    if len(actual_scene_numbers) != len(expected_scene_numbers):
        raise AssetValidationError("manifest must contain exactly one asset per scene")

    for asset in validated_manifest.assets:
        asset_path = _safe_asset_path(project_path, asset_root, asset.path)
        _validate_image(asset_path, asset.mime_type, asset.width, asset.height, asset.sha256)
    hashes = [asset.sha256 for asset in validated_manifest.assets]
    if len(hashes) != len(set(hashes)):
        raise AssetValidationError("asset SHA-256 values must be unique")
    return validated_manifest


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Validate a media asset manifest.")
    parser.add_argument("manifest", help="Visual asset manifest JSON")
    parser.add_argument("storyboard", help="Validated FinalOutputRecord JSON")
    parser.add_argument("project_root", help="Media project directory containing assets/")
    args = parser.parse_args()
    result = validate_asset_manifest(args.manifest, args.storyboard, args.project_root)
    print(f"Asset manifest valid: {result.project_id} ({len(result.assets)} assets)")
