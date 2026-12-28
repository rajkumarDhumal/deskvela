"""Entry point. The desktop shell runs `python -m app` with these variables:

PAI_TOKEN           access token for this launch (required)
PAI_PORT            port, or 0 for any free port (default 0)
PAI_STDIN_LIFELINE  "1": exit when stdin closes, so the backend never outlives the shell
PAI_DEV             "1": also accept the Vite development server's origin
PAI_DATA_DIR        folder for the database, logs and settings
"""

from __future__ import annotations

import asyncio
import json
import os
import socket
import sys
import threading

import uvicorn

from app.main import create_app


def _watch_stdin(server: uvicorn.Server) -> None:
    # os.read avoids holding the sys.stdin buffer lock, which can abort interpreter shutdown.
    while os.read(0, 1024):
        pass
    server.should_exit = True


async def _serve() -> None:
    token = os.environ.pop("PAI_TOKEN", "")  # popped so child processes never inherit it
    if not token:
        sys.exit("PAI_TOKEN is not set. Start the app through the desktop shell or tools/dev.ps1.")
    listener = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    listener.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
    listener.bind(("127.0.0.1", int(os.environ.get("PAI_PORT", "0"))))
    port = listener.getsockname()[1]
    app = create_app(token, dev=os.environ.get("PAI_DEV") == "1", port=port)

    config = uvicorn.Config(app, log_config=None, access_log=False, timeout_graceful_shutdown=3)
    server = uvicorn.Server(config)
    if os.environ.get("PAI_STDIN_LIFELINE") == "1":
        threading.Thread(target=_watch_stdin, args=(server,), daemon=True).start()

    serving = asyncio.create_task(server.serve(sockets=[listener]))
    while not server.started and not serving.done():  # noqa: ASYNC110 - uvicorn has no event
        await asyncio.sleep(0.02)
    if server.started:
        # The shell reads this one line to learn the port.
        print("PAI_READY " + json.dumps({"port": port}), flush=True)
    await serving
    if not server.started:
        sys.exit(1)


if __name__ == "__main__":
    asyncio.run(_serve())
