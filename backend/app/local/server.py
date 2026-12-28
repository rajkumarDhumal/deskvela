"""Starts and stops the private Ollama process."""

from __future__ import annotations

import asyncio
import json
import logging
import os
import socket
import subprocess
from pathlib import Path

import httpx2 as httpx

from app.config import PROJECT_ROOT, LocalSettings
from app.processes import kill_tree
from app.providers.base import ProviderError

log = logging.getLogger(__name__)
START_TIMEOUT_SECONDS = 30
MAX_LOG_BYTES = 5 * 1024 * 1024


class OllamaServer:
    def __init__(self, home: Path, log_file: Path) -> None:
        pin = json.loads((PROJECT_ROOT / "config" / "runtime.json").read_text(encoding="utf-8"))
        self._exe = home / "runtime" / f"ollama-{pin['ollama']['version']}" / "ollama.exe"
        self._models = home / "models"
        self._log_file = log_file
        self._process: subprocess.Popen[bytes] | None = None
        self.url = ""

    def installed(self) -> dict[str, int]:
        """Installed model names and sizes in bytes, read from disk without starting anything."""
        library = self._models / "manifests" / "registry.ollama.ai" / "library"
        found = {}
        for manifest in sorted(library.glob("*/*")):
            try:
                layers = json.loads(manifest.read_text(encoding="utf-8"))["layers"]
                size = sum(layer["size"] for layer in layers)
                found[f"{manifest.parent.name}:{manifest.name}"] = size
            except (OSError, ValueError, KeyError, TypeError):
                log.warning("Ignored an unreadable model manifest: %s", manifest)
        return found

    @property
    def running(self) -> bool:
        return self._process is not None and self._process.poll() is None

    async def start(self, settings: LocalSettings) -> None:
        if self.running:
            return
        if not self._exe.exists():
            raise ProviderError("The local model runtime is missing. Run tools/setup_ollama.ps1.")
        port = _free_port()
        self.url = f"http://127.0.0.1:{port}"
        env = os.environ | {
            "OLLAMA_HOST": f"127.0.0.1:{port}",
            "OLLAMA_MODELS": str(self._models),
            "OLLAMA_NO_CLOUD": "1",
            "OLLAMA_MAX_LOADED_MODELS": "1",
            "OLLAMA_NUM_PARALLEL": "1",
            "OLLAMA_FLASH_ATTENTION": "1" if settings.flash_attention else "0",
            "OLLAMA_KV_CACHE_TYPE": settings.kv_cache_type,
        }
        self._process = await asyncio.to_thread(self._spawn, env)
        try:
            await self._wait_until_ready()
        except BaseException:
            await self.stop()
            raise
        log.info("Ollama started on port %s", port)

    def _spawn(self, env: dict[str, str]) -> subprocess.Popen[bytes]:
        self._log_file.parent.mkdir(parents=True, exist_ok=True)
        too_big = self._log_file.exists() and self._log_file.stat().st_size > MAX_LOG_BYTES
        with self._log_file.open("wb" if too_big else "ab") as output:
            return subprocess.Popen(  # noqa: S603 - fixed path, no user input
                [self._exe, "serve"],
                env=env,
                stdin=subprocess.DEVNULL,
                stdout=output,
                stderr=output,
                creationflags=subprocess.CREATE_NO_WINDOW,
            )

    async def _wait_until_ready(self) -> None:
        try:
            async with (
                asyncio.timeout(START_TIMEOUT_SECONDS),
                httpx.AsyncClient(timeout=2, trust_env=False) as client,
            ):
                while self.running:
                    try:
                        if (await client.get(f"{self.url}/api/version")).is_success:
                            return
                    except httpx.TransportError:
                        pass
                    await asyncio.sleep(0.1)
        except TimeoutError:
            pass
        raise ProviderError("The local model runtime did not start. See data/logs/ollama.log.")

    async def stop(self) -> None:
        """Ends the server and its model runner, which frees all of their RAM and VRAM."""
        process, self._process = self._process, None
        if process is not None:
            await asyncio.to_thread(kill_tree, process.pid)
            process.poll()  # collects the exit code
            log.info("Ollama stopped")


def _free_port() -> int:
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        return probe.getsockname()[1]
