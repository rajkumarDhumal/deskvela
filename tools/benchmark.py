"""Measures local model performance through the app's own code.

Run from the backend folder, one configuration at a time, with nothing else heavy running:
    uv run python ../tools/benchmark.py MODEL [--context 4096] [--kv f16] [--layers -1] [--think]

Each run takes about a minute. It adds one line to docs/benchmarks.jsonl.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import statistics
import sys
import tempfile
import time
from datetime import date
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))

import psutil  # noqa: E402
from app.config import LocalSettings, app_home  # noqa: E402
from app.local.provider import LocalProvider  # noqa: E402
from app.local.server import OllamaServer  # noqa: E402
from app.metrics import MetricsSampler  # noqa: E402
from app.providers.base import ChatMessage, ChatRequest, Completed, TextDelta  # noqa: E402

SHORT = [
    "Explain in a few paragraphs why the sky is blue and why sunsets are red.",
    "Describe how to plan a relaxed three-day trip to the mountains with two friends.",
    "Give me your honest opinion: is it better to learn one instrument well or three badly?",
]
PARAGRAPH = (
    "The harbour town woke slowly that morning. Fishermen mended their nets beside the wall, "
    "a baker carried warm loaves across the square, and somewhere above the rooftops a bell "
    "counted the hour while gulls argued over scraps near the boats. "
)  # about 55 tokens


async def measure(provider: LocalProvider, model: str, prompt: str, limit: int) -> dict:
    request = ChatRequest(model, [ChatMessage("user", prompt)], {"num_predict": limit, "seed": 1})
    started, first, done = time.perf_counter(), None, None
    async for event in provider.stream_chat(request):
        if isinstance(event, TextDelta) and first is None:
            first = time.perf_counter() - started
        elif isinstance(event, Completed):
            done = event
    return {
        "first_text_s": round(first, 2) if first else None,
        "tokens_per_s": done.tokens_per_second,
        "input_tokens": done.input_tokens,
        "output_tokens": done.output_tokens,
    }


async def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("model")
    parser.add_argument("--context", type=int, default=4096)
    parser.add_argument("--kv", default="f16", choices=["f16", "q8_0", "q4_0"])
    parser.add_argument("--layers", type=int, default=-1)
    parser.add_argument("--think", action="store_true")
    parser.add_argument("--note", default="")
    args = parser.parse_args()
    settings = LocalSettings(
        model=args.model, context_length=args.context, kv_cache_type=args.kv,
        gpu_layers=args.layers, thinking=args.think,
    )
    sampler = MetricsSampler()
    log = Path(tempfile.gettempdir()) / "personal-ai-benchmark.log"
    provider = LocalProvider(OllamaServer(app_home(), log), lambda: settings, sampler.free_vram_mb)
    samples: list[dict] = []

    async def watch() -> None:
        while True:
            samples.append(await asyncio.to_thread(sampler.sample))
            await asyncio.sleep(0.5)

    before = sampler.sample()
    watcher = asyncio.create_task(watch())
    try:
        started = time.perf_counter()
        await provider.load(force=True)
        load_s = round(time.perf_counter() - started, 1)
        status = await provider.status()
        generating_from = len(samples)
        limit = 1024 if args.think else 160
        short = [await measure(provider, args.model, prompt, limit) for prompt in SHORT]
        filler = PARAGRAPH * int(args.context * 0.6 / 55)
        long = await measure(provider, args.model, f"{filler}\n\nSummarise this in two sentences.", 80)
    finally:
        watcher.cancel()
        await provider.close()
    active = samples[generating_from:]
    result = {
        "date": date.today().isoformat(), "model": args.model, "context": args.context,
        "kv": args.kv, "layers": args.layers, "think": args.think, "note": args.note,
        "load_s": load_s,
        "first_text_s": statistics.median(r["first_text_s"] or 0 for r in short),
        "tokens_per_s": statistics.median(r["tokens_per_s"] for r in short),
        "tokens_per_s_range": [min(r["tokens_per_s"] for r in short), max(r["tokens_per_s"] for r in short)],
        "long_prompt": long,
        "model_mb": status["size_mb"], "on_gpu_mb": status["vram_mb"],
        "ram_before_mb": before["ram_used_mb"],
        "peak_ram_added_mb": max(s["ram_used_mb"] for s in samples) - before["ram_used_mb"],
        "peak_vram_mb": max((s["gpu"]["vram_used_mb"] for s in samples if s["gpu"]), default=None),
        "vram_before_mb": before["gpu"]["vram_used_mb"] if before["gpu"] else None,
        "avg_cpu_percent": round(statistics.mean(s["cpu_percent"] for s in active)),
        "avg_gpu_percent": round(statistics.mean(s["gpu"]["percent"] for s in active if s["gpu"])),
        "brave_open": any(p.info["name"] == "brave.exe" for p in psutil.process_iter(["name"])),
    }
    line = json.dumps(result)
    with (ROOT / "docs" / "benchmarks.jsonl").open("a", encoding="utf-8") as output:
        output.write(line + "\n")
    print(line)


asyncio.run(main())
