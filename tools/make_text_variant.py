"""Creates a text-only variant of an installed Ollama model.

The variant is a second manifest that points at the same weight files, so it uses no extra disk
space. Leaving out the vision part frees several hundred MB of VRAM for model layers.

    uv run python ../tools/make_text_variant.py qwen3.5:4b-q4_K_M
"""

import json
import os
import sys
from pathlib import Path

HOME = Path(os.environ.get("PAI_HOME") or Path(os.environ["LOCALAPPDATA"]) / "PersonalAI")
LIBRARY = HOME / "models" / "manifests" / "registry.ollama.ai" / "library"

family, _, tag = sys.argv[1].partition(":")
manifest = json.loads((LIBRARY / family / tag).read_text(encoding="utf-8"))
VISION = "application/vnd.ollama.image.projector"
layers = [layer for layer in manifest["layers"] if layer["mediaType"] != VISION]
if len(layers) == len(manifest["layers"]):
    sys.exit(f"{sys.argv[1]} has no separate vision part")
manifest["layers"] = layers
target = LIBRARY / f"{family}-text" / tag
target.parent.mkdir(parents=True, exist_ok=True)
target.write_text(json.dumps(manifest, separators=(",", ":")), encoding="utf-8")
print(f"Created {family}-text:{tag}")
