import os
import subprocess
import tempfile
from datetime import datetime, timezone
from pathlib import Path

import requests as _requests


def execute(tool_call: dict, repo_root: str) -> dict:
    """Execute an approved tool call and return a structured log entry."""
    tool = tool_call.get("tool", "")
    args = tool_call.get("args", {})

    if tool == "shell":
        return _shell(args, repo_root)
    if tool == "git":
        return _git(args, repo_root)
    if tool == "http":
        return _http(args)
    if tool == "patch":
        return _patch(args, repo_root)

    entry = _entry(tool, None, None, 1, "", f"Unknown tool: {tool!r}")
    _log(entry)
    return entry


# ---------------------------------------------------------------------------
# Tool implementations
# ---------------------------------------------------------------------------

def _shell(args: dict, repo_root: str) -> dict:
    command = args.get("command", "")
    cwd = args.get("cwd") or repo_root
    # shell=True is intentional: the shell tool exposes a full shell to the user.
    # Every command is presented for explicit approval before this function is called.
    result = subprocess.run(  # noqa: S602
        command,
        shell=True,
        cwd=cwd,
        capture_output=True,
        text=True,
    )
    entry = _entry("shell", command, cwd, result.returncode, result.stdout, result.stderr)
    _log(entry)
    return entry


def _git(args: dict, repo_root: str) -> dict:
    git_args = args.get("args", [])
    cwd = args.get("cwd") or repo_root
    if isinstance(git_args, str):
        git_args = git_args.split()
    command_list = ["git"] + list(git_args)
    command_str = " ".join(command_list)
    result = subprocess.run(
        command_list,
        cwd=cwd,
        capture_output=True,
        text=True,
    )
    entry = _entry("git", command_str, cwd, result.returncode, result.stdout, result.stderr)
    _log(entry)
    return entry


def _http(args: dict) -> dict:
    method = args.get("method", "GET").upper()
    url = args.get("url", "")
    headers = args.get("headers") or {}
    body = args.get("body")
    command_str = f"{method} {url}"
    try:
        resp = _requests.request(method, url, headers=headers, data=body, timeout=30)
        stdout = resp.text
        stderr = ""
        exit_code = 0 if resp.ok else 1
    except Exception as exc:
        stdout = ""
        stderr = str(exc)
        exit_code = 1
    entry = _entry("http", command_str, None, exit_code, stdout, stderr)
    _log(entry)
    return entry


def _patch(args: dict, repo_root: str) -> dict:
    file_path = args.get("path", "")
    diff_content = args.get("diff", "")
    command_str = f"patch {file_path}"

    # Prevent path traversal
    repo = Path(repo_root).resolve()
    target = (repo / file_path).resolve()
    try:
        target.relative_to(repo)
    except ValueError:
        entry = _entry(
            "patch", command_str, repo_root, 1, "",
            f"Path escape denied: {file_path!r} is outside repo root",
        )
        _log(entry)
        return entry

    diff_file = None
    try:
        with tempfile.NamedTemporaryFile(mode="w", suffix=".diff", delete=False) as fh:
            fh.write(diff_content)
            diff_file = fh.name
        result = subprocess.run(
            ["patch", str(target), "-i", diff_file],
            cwd=repo_root,
            capture_output=True,
            text=True,
        )
        exit_code = result.returncode
        stdout = result.stdout
        stderr = result.stderr
    except FileNotFoundError:
        exit_code = 1
        stdout = ""
        stderr = "patch command not found"
    finally:
        if diff_file and os.path.exists(diff_file):
            os.unlink(diff_file)

    entry = _entry("patch", command_str, repo_root, exit_code, stdout, stderr)
    _log(entry)
    return entry


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _entry(
    tool: str,
    command,
    cwd,
    exit_code: int,
    stdout: str,
    stderr: str,
) -> dict:
    return {
        "tool": tool,
        "command": command,
        "cwd": cwd,
        "exit_code": exit_code,
        "stdout": stdout,
        "stderr": stderr,
        "timestamp": _now(),
    }


def _log(entry: dict) -> None:
    print(
        f"[executor] {entry['timestamp']} | {entry['tool']} | "
        f"exit={entry['exit_code']} | cmd={entry['command']!r}"
    )
