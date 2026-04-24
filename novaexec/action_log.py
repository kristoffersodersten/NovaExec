"""
Append-only JSONL action log for NovaExec.

Every tool call — whether approved or declined — is recorded with:
  timestamp   ISO-8601 UTC
  tool        name of the tool
  cwd         working directory at execution time
  content_hash  SHA-256 of the full command / diff
  approved    bool — user decision
  exit_code   int or null (null when declined or not yet executed)
  stdout      string or null
  stderr      string or null
"""

import datetime
import hashlib
import json
import os
from typing import Any


class ActionLogger:
    """Append-only JSONL logger for all tool actions."""

    def __init__(self, log_file: str) -> None:
        self.log_file = log_file
        log_dir = os.path.dirname(log_file)
        if log_dir:
            os.makedirs(log_dir, exist_ok=True)

    def log(
        self,
        *,
        tool: str,
        cwd: str,
        content: str,
        approved: bool,
        exit_code: int | None = None,
        stdout: str | None = None,
        stderr: str | None = None,
        extra: dict[str, Any] | None = None,
    ) -> None:
        """Append one log entry to the JSONL file."""
        entry: dict[str, Any] = {
            "timestamp": datetime.datetime.now(datetime.timezone.utc).isoformat(),
            "tool": tool,
            "cwd": cwd,
            "content_hash": hashlib.sha256(content.encode()).hexdigest(),
            "content_preview": content[:200],
            "approved": approved,
            "exit_code": exit_code,
            "stdout": stdout,
            "stderr": stderr,
        }
        if extra:
            entry.update(extra)

        with open(self.log_file, "a", encoding="utf-8") as fh:
            fh.write(json.dumps(entry, ensure_ascii=False) + "\n")
