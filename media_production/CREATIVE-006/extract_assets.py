"""Extract the six artwork regions from the approved CREATIVE-006 composite."""

from pathlib import Path
import hashlib
import json
import sys

from PIL import Image

# Allow the project-specific script to be run directly from the repository root.
sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from src.media.contracts import AssetEntry, VisualAssetManifest


PROJECT_DIR = Path(__file__).parent
SOURCE = PROJECT_DIR / "incoming/original_storyboard.web"
OUTPUT_DIR = PROJECT_DIR / "assets"
PROMPTS = PROJECT_DIR / "image_prompts.json"
MANIFEST = PROJECT_DIR / "manifest.json"

# Interior artwork rectangles, excluding the black panel border and caption area.
# Coordinates use Pillow's left, upper, right, lower convention.
CROP_COORDINATES = {
    1: (13, 14, 503, 330),
    2: (521, 14, 1015, 330),
    3: (1033, 14, 1523, 330),
    4: (13, 508, 503, 822),
    5: (521, 508, 1015, 822),
    6: (1033, 508, 1523, 822),
}
CANVAS_SIZE = (576, 324)
PADDING_COLOUR = (255, 255, 255)


def extract_assets() -> None:
    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
    with Image.open(SOURCE) as composite:
        if composite.size != (1536, 1024):
            raise ValueError(f"unexpected composite dimensions: {composite.size}")
        for scene_number, coordinates in CROP_COORDINATES.items():
            crop = composite.crop(coordinates).convert("RGB")
            scale = min(CANVAS_SIZE[0] / crop.width, CANVAS_SIZE[1] / crop.height)
            resized_size = (round(crop.width * scale), round(crop.height * scale))
            resized = crop.resize(resized_size, Image.Resampling.LANCZOS)
            canvas = Image.new("RGB", CANVAS_SIZE, PADDING_COLOUR)
            offset = (
                (CANVAS_SIZE[0] - resized.width) // 2,
                (CANVAS_SIZE[1] - resized.height) // 2,
            )
            canvas.paste(resized, offset)
            canvas.save(OUTPUT_DIR / f"scene_{scene_number:03d}.png", format="PNG")


def build_manifest() -> None:
    prompt_data = json.loads(PROMPTS.read_text(encoding="utf-8"))
    entries = []
    for prompt in prompt_data["prompts"]:
        asset_path = OUTPUT_DIR / f"scene_{prompt['scene_number']:03d}.png"
        entries.append(
            AssetEntry(
                scene_number=prompt["scene_number"],
                path=f"assets/scene_{prompt['scene_number']:03d}.png",
                provider="external",
                provenance="Externally generated ChatGPT illustration extracted from approved composite; not generated from the deterministic prompt.",
                planned_prompt=prompt["planned_prompt"],
                generation_prompt=None,
                sha256=hashlib.sha256(asset_path.read_bytes()).hexdigest(),
                width=576,
                height=324,
                mime_type="image/png",
            )
        )
    manifest = VisualAssetManifest(
        project_id=prompt_data["project_id"],
        storyboard_sha256=prompt_data["input_record_sha256"],
        assets=entries,
    )
    MANIFEST.write_text(manifest.model_dump_json(indent=2), encoding="utf-8")


if __name__ == "__main__":
    extract_assets()
    build_manifest()
