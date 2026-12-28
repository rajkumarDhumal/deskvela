from __future__ import annotations

import psutil


def kill_tree(pid: int, wait_seconds: float = 10) -> None:
    """Ends a process and everything it started."""
    try:
        parent = psutil.Process(pid)
        family = [*parent.children(recursive=True), parent]
    except psutil.NoSuchProcess:
        return
    for member in family:
        try:
            member.kill()
        except psutil.NoSuchProcess:
            continue
    psutil.wait_procs(family, timeout=wait_seconds)
