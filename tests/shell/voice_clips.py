"""Speaks sentences for the live voice test: `voice_clips.py FOLDER` with JSON on standard input,
{"name": ["text", speaker], ...}. Writes FOLDER/name.wav. Run with the backend's Python."""

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parents[2] / "backend"))
from app.voice.engine import SpeechEngine  # noqa: E402

folder, engine = Path(sys.argv[1]), SpeechEngine(Path(sys.argv[2]))
for name, (text, speaker) in json.load(sys.stdin).items():
    (folder / f"{name}.wav").write_bytes(engine.speak(text, speaker, 1.0))
