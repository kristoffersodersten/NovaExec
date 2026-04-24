"""
Approval-gated tool runner for NovaExec.

Every tool call follows the same lifecycle:
  1. Display the proposed action (full command / diff) via Rich.
  2. Ask the user for explicit approval (y/N).
  3. Log the approval decision.
  4. If approved, execute and log the result.
  5. Return a text summary added to the conversation history.

Supported tools
---------------
shell        Run an arbitrary bash command in the repo root.
apply_patch  Apply a unified diff via ``git apply`` after path-validation.
git          Run a git sub-command (``git <cmd>``).
http         Make an HTTP request via the ``curl`` CLI.
build        Run a build/test command (xcodebuild, swift, pytest, etc.).
"""

import os
import re
import shlex
import subprocess
import tempfile
from typing import Any

from rich.console import Console
from rich.panel import Panel
from rich.prompt import Confirm
from rich.syntax import Syntax

from ..action_log import ActionLogger
from ..repo_fs import RepoFS

# Maximum output bytes shown inline
_MAX_OUTPUT = 4000

# Pseudo-paths used in unified diffs that are not real files
_SPECIAL_PATCH_PATHS: frozenset[str] = frozenset({"/dev/null", "dev/null", "nul"})


class ToolRunner:
    """Executes proposed actions after obtaining explicit user approval."""

    def __init__(
        self,
        repo_fs: RepoFS,
        logger: ActionLogger,
        console: Console,
    ) -> None:
        self.repo_fs = repo_fs
        self.logger = logger
        self.console = console

    # ------------------------------------------------------------------
    # Public entry point
    # ------------------------------------------------------------------

    def execute_actions(
        self,
        actions: list[dict[str, Any]],
        messages: list[dict[str, str]],
    ) -> None:
        """Process *actions* in order, adding results to *messages*."""
        results: list[str] = []
        for action in actions:
            result = self._dispatch(action)
            if result is not None:
                results.append(result)

        if results:
            messages.append(
                {
                    "role": "user",
                    "content": "[Tool execution results]\n\n" + "\n\n---\n\n".join(results),
                }
            )

    # ------------------------------------------------------------------
    # Dispatch
    # ------------------------------------------------------------------

    def _dispatch(self, action: dict[str, Any]) -> str | None:
        tool = action.get("tool")
        handlers = {
            "shell": self._handle_shell,
            "apply_patch": self._handle_apply_patch,
            "git": self._handle_git,
            "http": self._handle_http,
            "build": self._handle_build,
        }
        handler = handlers.get(tool)  # type: ignore[arg-type]
        if handler is None:
            self.console.print(f"[bold red]Unknown tool:[/] {tool!r}")
            return None
        return handler(action)

    # ------------------------------------------------------------------
    # Approval helper
    # ------------------------------------------------------------------

    def _ask_approval(self, tool: str) -> bool:
        return Confirm.ask(
            f"  [bold yellow]Execute[/] [cyan]{tool}[/]?", default=False
        )

    # ------------------------------------------------------------------
    # Subprocess helper
    # ------------------------------------------------------------------

    def _run(
        self,
        cmd: list[str],
        *,
        input_text: str | None = None,
    ) -> tuple[int, str, str]:
        result = subprocess.run(
            cmd,
            cwd=self.repo_fs.repo_root,
            capture_output=True,
            text=True,
            input=input_text,
        )
        return result.returncode, result.stdout, result.stderr

    # ------------------------------------------------------------------
    # Tool: shell
    # ------------------------------------------------------------------

    def _handle_shell(self, action: dict[str, Any]) -> str | None:
        cmd = action.get("cmd", "").strip()
        if not cmd:
            self.console.print("[red]shell action is missing 'cmd'.[/]")
            return None

        self.console.print(
            Panel(
                f"[bold green]$ {cmd}[/]\n[dim]cwd: {self.repo_fs.repo_root}[/]",
                title="[bold yellow]Proposed action · shell[/]",
                border_style="yellow",
            )
        )
        approved = self._ask_approval("shell")
        if not approved:
            self.logger.log(
                tool="shell", cwd=self.repo_fs.repo_root, content=cmd, approved=False
            )
            self.console.print("[dim]  → Skipped.[/]")
            return f"shell: SKIPPED\n$ {cmd}"

        code, stdout, stderr = self._run(["bash", "-c", cmd])
        self.logger.log(
            tool="shell",
            cwd=self.repo_fs.repo_root,
            content=cmd,
            approved=True,
            exit_code=code,
            stdout=stdout,
            stderr=stderr,
        )
        self._show_result(code, stdout, stderr)
        return _format_result("shell", cmd, code, stdout, stderr)

    # ------------------------------------------------------------------
    # Tool: apply_patch
    # ------------------------------------------------------------------

    def _handle_apply_patch(self, action: dict[str, Any]) -> str | None:
        diff = action.get("diff", "")
        if not diff:
            self.console.print("[red]apply_patch action is missing 'diff'.[/]")
            return None

        # 1. Validate paths before showing the diff to the user
        try:
            affected = self._validate_patch_paths(diff)
        except ValueError as exc:
            self.console.print(f"[bold red]Patch rejected (path violation):[/] {exc}")
            self.logger.log(
                tool="apply_patch",
                cwd=self.repo_fs.repo_root,
                content=diff,
                approved=False,
                extra={"rejection_reason": str(exc)},
            )
            return f"apply_patch: REJECTED — {exc}"

        # 2. Show full diff
        self.console.print(
            Panel(
                Syntax(diff, "diff", theme="monokai"),
                title="[bold yellow]Proposed action · apply_patch[/]",
                border_style="yellow",
            )
        )
        if affected:
            self.console.print(
                f"[dim]  Affected files: {', '.join(affected)}[/]"
            )

        # 3. git apply --check
        patch_file = self._write_temp_patch(diff)
        try:
            check_code, _, check_err = self._run(
                ["git", "apply", "--check", patch_file]
            )
        finally:
            os.unlink(patch_file)

        if check_code != 0:
            self.console.print(
                f"[bold red]git apply --check failed:[/]\n{check_err}"
            )
            self.logger.log(
                tool="apply_patch",
                cwd=self.repo_fs.repo_root,
                content=diff,
                approved=False,
                extra={"check_error": check_err},
            )
            return f"apply_patch: CHECK FAILED\n{check_err}"

        self.console.print("[green]  ✓ git apply --check passed[/]")

        # 4. Ask approval
        approved = self._ask_approval("apply_patch")
        if not approved:
            self.logger.log(
                tool="apply_patch",
                cwd=self.repo_fs.repo_root,
                content=diff,
                approved=False,
            )
            self.console.print("[dim]  → Skipped.[/]")
            return "apply_patch: SKIPPED"

        # 5. Apply
        patch_file = self._write_temp_patch(diff)
        try:
            code, stdout, stderr = self._run(["git", "apply", patch_file])
        finally:
            os.unlink(patch_file)

        self.logger.log(
            tool="apply_patch",
            cwd=self.repo_fs.repo_root,
            content=diff,
            approved=True,
            exit_code=code,
            stdout=stdout,
            stderr=stderr,
        )

        if code != 0:
            self.console.print(f"[bold red]git apply failed:[/]\n{stderr}")
            return f"apply_patch: FAILED\n{stderr}"

        # 6. Show post-apply status
        _, status_out, _ = self._run(["git", "status", "--porcelain"])
        _, diff_names, _ = self._run(["git", "diff", "--name-only"])
        self.console.print(
            Panel(
                f"[green]Patch applied successfully.[/]\n\n"
                f"[bold]git status --porcelain:[/]\n{status_out or '(clean)'}\n\n"
                f"[bold]Changed files:[/]\n{diff_names or '(none)'}",
                title="[green]apply_patch · done[/]",
                border_style="green",
            )
        )
        return (
            f"apply_patch: SUCCESS\n"
            f"Changed files:\n{diff_names}\n"
            f"git status:\n{status_out}"
        )

    # ------------------------------------------------------------------
    # Tool: git
    # ------------------------------------------------------------------

    def _handle_git(self, action: dict[str, Any]) -> str | None:
        cmd = action.get("cmd", "").strip()
        if not cmd:
            self.console.print("[red]git action is missing 'cmd'.[/]")
            return None

        full_cmd = f"git {cmd}"
        self.console.print(
            Panel(
                f"[bold green]$ {full_cmd}[/]\n[dim]cwd: {self.repo_fs.repo_root}[/]",
                title="[bold yellow]Proposed action · git[/]",
                border_style="yellow",
            )
        )
        approved = self._ask_approval("git")
        if not approved:
            self.logger.log(
                tool="git", cwd=self.repo_fs.repo_root, content=full_cmd, approved=False
            )
            self.console.print("[dim]  → Skipped.[/]")
            return f"git: SKIPPED\n$ {full_cmd}"

        try:
            parts = shlex.split(cmd)
        except ValueError as exc:
            self.console.print(f"[red]Could not parse git command: {exc}[/]")
            return f"git: PARSE ERROR — {exc}"

        code, stdout, stderr = self._run(["git"] + parts)
        self.logger.log(
            tool="git",
            cwd=self.repo_fs.repo_root,
            content=full_cmd,
            approved=True,
            exit_code=code,
            stdout=stdout,
            stderr=stderr,
        )
        self._show_result(code, stdout, stderr)
        return _format_result("git", full_cmd, code, stdout, stderr)

    # ------------------------------------------------------------------
    # Tool: http
    # ------------------------------------------------------------------

    def _handle_http(self, action: dict[str, Any]) -> str | None:
        method = action.get("method", "GET").upper()
        url = action.get("url", "").strip()
        headers: dict[str, str] = action.get("headers") or {}
        body: str | None = action.get("body")

        if not url:
            self.console.print("[red]http action is missing 'url'.[/]")
            return None

        # Build a display-friendly curl command
        curl_parts = ["curl", "-s", "-X", method]
        for key, val in headers.items():
            curl_parts += ["-H", f"{key}: {val}"]
        if body:
            curl_parts += ["-d", body]
        curl_parts.append(url)
        curl_display = _join_cmd(curl_parts)

        self.console.print(
            Panel(
                f"[bold green]{curl_display}[/]",
                title="[bold yellow]Proposed action · http[/]",
                border_style="yellow",
            )
        )
        approved = self._ask_approval("http")
        if not approved:
            self.logger.log(
                tool="http",
                cwd=self.repo_fs.repo_root,
                content=curl_display,
                approved=False,
            )
            self.console.print("[dim]  → Skipped.[/]")
            return "http: SKIPPED"

        # Execute via curl, appending HTTP status code at the end
        exec_parts = [
            "curl", "-s",
            "-w", "\n--- HTTP %{http_code} ---",
            "-X", method,
        ]
        for key, val in headers.items():
            exec_parts += ["-H", f"{key}: {val}"]
        if body:
            exec_parts += ["-d", body]
        exec_parts.append(url)

        code, stdout, stderr = self._run(exec_parts)
        self.logger.log(
            tool="http",
            cwd=self.repo_fs.repo_root,
            content=curl_display,
            approved=True,
            exit_code=code,
            stdout=stdout,
            stderr=stderr,
        )
        self._show_result(code, stdout, stderr)
        return _format_result("http", curl_display, code, stdout, stderr)

    # ------------------------------------------------------------------
    # Tool: build
    # ------------------------------------------------------------------

    def _handle_build(self, action: dict[str, Any]) -> str | None:
        cmd = action.get("cmd", "").strip()
        if not cmd:
            self.console.print("[red]build action is missing 'cmd'.[/]")
            return None

        self.console.print(
            Panel(
                f"[bold green]$ {cmd}[/]\n[dim]cwd: {self.repo_fs.repo_root}[/]",
                title="[bold yellow]Proposed action · build[/]",
                border_style="yellow",
            )
        )
        approved = self._ask_approval("build")
        if not approved:
            self.logger.log(
                tool="build", cwd=self.repo_fs.repo_root, content=cmd, approved=False
            )
            self.console.print("[dim]  → Skipped.[/]")
            return f"build: SKIPPED\n$ {cmd}"

        code, stdout, stderr = self._run(["bash", "-c", cmd])
        self.logger.log(
            tool="build",
            cwd=self.repo_fs.repo_root,
            content=cmd,
            approved=True,
            exit_code=code,
            stdout=stdout,
            stderr=stderr,
        )
        self._show_result(code, stdout, stderr)
        return _format_result("build", cmd, code, stdout, stderr)

    # ------------------------------------------------------------------
    # Patch path validation
    # ------------------------------------------------------------------

    def _validate_patch_paths(self, diff: str) -> list[str]:
        """Extract and validate all file paths mentioned in *diff*.

        Raises ``ValueError`` if any path escapes the repo root.
        Returns deduplicated list of affected relative paths.
        """
        paths: list[str] = []

        for line in diff.splitlines():
            # git diff header: diff --git a/path b/path
            m = re.match(r"^diff --git a/(.+) b/(.+)$", line)
            if m:
                for p in (m.group(1), m.group(2)):
                    if p not in _SPECIAL_PATCH_PATHS and p not in paths:
                        self.repo_fs.resolve_path(p)  # raises on escape
                        paths.append(p)
                continue

            # +++ b/path or +++ path  (unified diff, new file side)
            m2 = re.match(r"^\+\+\+ (?:b/)?(.+?)(?:\t.*)?$", line)
            if m2:
                p = m2.group(1).strip()
                if p not in _SPECIAL_PATCH_PATHS and p not in paths:
                    self.repo_fs.resolve_path(p)  # raises on escape
                    paths.append(p)

        return paths

    # ------------------------------------------------------------------
    # Internal helpers
    # ------------------------------------------------------------------

    def _write_temp_patch(self, diff: str) -> str:
        """Write *diff* to a temp file and return its path."""
        fd, path = tempfile.mkstemp(suffix=".patch")
        with os.fdopen(fd, "w") as fh:
            fh.write(diff)
        return path

    def _show_result(self, code: int, stdout: str, stderr: str) -> None:
        combined = (stdout + stderr).strip()
        if combined:
            truncated = combined[:_MAX_OUTPUT]
            if len(combined) > _MAX_OUTPUT:
                truncated += "\n[dim]… (output truncated)[/]"
            color = "green" if code == 0 else "red"
            self.console.print(
                Panel(
                    truncated,
                    title=f"[{color}]Result  (exit {code})[/]",
                    border_style=color,
                )
            )
        else:
            self.console.print(f"[dim]  Exit code: {code}[/]")


# ---------------------------------------------------------------------------
# Module-level helpers
# ---------------------------------------------------------------------------


def _format_result(tool: str, cmd: str, code: int, stdout: str, stderr: str) -> str:
    return (
        f"{tool}: exit_code={code}\n"
        f"command: {cmd}\n"
        f"stdout:\n{stdout}\n"
        f"stderr:\n{stderr}"
    )


def _join_cmd(parts: list[str]) -> str:
    """Return a single shell-quoted display string for *parts*."""
    return " ".join(shlex.quote(p) for p in parts)
