"""
Structured event log written by the USUM Client for the telemetry tools.

Each line is one JSON object: {"time": <epoch seconds>, "event": <kind>, ...}.
tools/azahar_telemetry.py tails this file and merges the events into its
session log, so the analyzer can line up "item received / held / written"
with what it saw in RAM. Writing is best effort: a failure disables the log
and never disturbs the client.

Location (first match): --event-log, $USUMAP_CLIENT_EVENTS,
$USUMAP_CACHE_DIR/client_events.jsonl, ~/.cache/usumap/client_events.jsonl.
"""

from __future__ import annotations

import json
import logging
import os
import threading
import time
from pathlib import Path
from typing import Any, Optional

FILE_NAME = "client_events.jsonl"
MAX_BYTES = 5 * 1024 * 1024  # truncated at client start-up when larger


def default_path() -> Path:
    configured = os.environ.get("USUMAP_CLIENT_EVENTS")
    if configured:
        return Path(configured)
    cache = os.environ.get("USUMAP_CACHE_DIR")
    if cache:
        return Path(cache) / FILE_NAME
    return Path.home() / ".cache" / "usumap" / FILE_NAME


class EventLog:
    def __init__(self, path: Optional[Path], max_bytes: int = MAX_BYTES) -> None:
        self.path = path
        self._lock = threading.Lock()
        self._file = None
        if path is None:
            return
        try:
            path.parent.mkdir(parents=True, exist_ok=True)
            mode = "w" if path.exists() and path.stat().st_size > max_bytes else "a"
            self._file = open(path, mode, encoding="utf-8")
        except OSError:
            self._file = None

    @property
    def enabled(self) -> bool:
        return self._file is not None

    def emit(self, event: str, **fields: Any) -> None:
        if self._file is None:
            return
        record = {"time": round(time.time(), 3), "event": event, **fields}
        try:
            line = json.dumps(record, default=str, separators=(",", ":"))
            with self._lock:
                self._file.write(line + "\n")
                self._file.flush()
        except (OSError, ValueError, TypeError):
            self.close()

    def close(self) -> None:
        with self._lock:
            if self._file is not None:
                try:
                    self._file.close()
                except OSError:
                    pass
                self._file = None


class EventLogHandler(logging.Handler):
    """Mirrors client warnings/errors into the event log."""

    def __init__(self, log: EventLog, level: int = logging.WARNING) -> None:
        super().__init__(level)
        self.log = log

    def emit(self, record: logging.LogRecord) -> None:
        try:
            message = record.getMessage()
        except Exception:
            message = str(record.msg)
        self.log.emit("log", level=record.levelname.lower(), message=message)
