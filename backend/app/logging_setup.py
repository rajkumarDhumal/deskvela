"""JSON-lines logging with secret redaction applied to every record."""

from __future__ import annotations

import json
import logging
import re
import sys
from datetime import UTC, datetime
from logging.handlers import RotatingFileHandler
from pathlib import Path

from app.config import LoggingSettings

_BARE_SECRETS = [
    re.compile(r"sk-ant-[A-Za-z0-9_\-]+"),
    re.compile(r"\b(?:gh[pousr]_|github_pat_|AKIA|AIza|xox[abprs]-|sk-)[A-Za-z0-9_\-]{16,}"),
    re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----[\s\S]*?(?:-----END [A-Z ]*-----|\Z)"),
    re.compile(r"(?i)(?<=bearer )[A-Za-z0-9._~+/=\-]+"),
]
_NAMED_SECRET = re.compile(
    r"(?i)(?<![a-z])((?:api[_-]?key|token|password|secret)[\"']?\s*[:=]\s*[\"']?)[^\s\"'&,}]+"
)


class Redactor:
    def __init__(self, *secrets: str) -> None:
        self._secrets = [s for s in secrets if s]

    def __call__(self, text: str) -> str:
        for secret in self._secrets:
            text = text.replace(secret, "[REDACTED]")
        for pattern in _BARE_SECRETS:
            text = pattern.sub("[REDACTED]", text)
        return _NAMED_SECRET.sub(r"\1[REDACTED]", text)


class JsonFormatter(logging.Formatter):
    def __init__(self, redact: Redactor) -> None:
        super().__init__()
        self._redact = redact

    def format(self, record: logging.LogRecord) -> str:
        entry = {
            "time": datetime.fromtimestamp(record.created, UTC).isoformat(timespec="milliseconds"),
            "level": record.levelname,
            "logger": record.name,
            "message": self._redact(record.getMessage()),
        }
        if record.exc_info:
            entry["exception"] = self._redact(self.formatException(record.exc_info))
        return json.dumps(entry, ensure_ascii=False)


def configure_logging(settings: LoggingSettings, log_dir: Path, *secrets: str) -> None:
    log_dir.mkdir(parents=True, exist_ok=True)
    formatter = JsonFormatter(Redactor(*secrets))
    handlers: list[logging.Handler] = [
        RotatingFileHandler(
            log_dir / "backend.log",
            maxBytes=settings.max_file_mb * 1024 * 1024,
            backupCount=settings.backup_files,
            encoding="utf-8",
        ),
        logging.StreamHandler(sys.stderr),
    ]
    root = logging.getLogger()
    for old in root.handlers[:]:
        root.removeHandler(old)
        old.close()
    for handler in handlers:
        handler.setFormatter(formatter)
        root.addHandler(handler)
    root.setLevel(settings.level)
    for name in ("uvicorn", "uvicorn.error", "uvicorn.access"):
        logger = logging.getLogger(name)
        logger.handlers.clear()
        logger.propagate = True
    # Request lines from HTTP clients add noise and can contain query strings.
    logging.getLogger("httpx2").setLevel(logging.WARNING)
