"""
NovaExec CLI entry point.

Usage
-----
    novaexec --provider ollama
    novaexec --provider deepseek
    novaexec --provider ollama --log-file /path/to/actions.jsonl
"""

import os
import subprocess
import sys

import click
from rich.console import Console
from rich.panel import Panel
from rich.prompt import Prompt

from . import __version__
from .action_log import ActionLogger
from .protocol import parse_model_response
from .providers.deepseek import DeepSeekProvider
from .providers.ollama import OllamaProvider
from .repo_fs import RepoFS
from .tools.runner import ToolRunner

console = Console()

_PROVIDER_MAP = {
    "ollama": OllamaProvider,
    "deepseek": DeepSeekProvider,
}

# ---------------------------------------------------------------------------
# System prompt
# ---------------------------------------------------------------------------

_SYSTEM_PROMPT_TEMPLATE = """\
You are NovaExec, a deterministic terminal agent running inside the git \
repository at {repo_root}.

STRICT OUTPUT FORMAT
====================
You MUST reply with ONLY a single JSON object — no prose, no markdown outside \
the JSON block.  Wrap the JSON in a fenced code block:

```json
{{
  "thought_summary": "<brief explanation shown to the user>",
  "read_files": ["relative/path/to/file", ...],
  "proposed_actions": [
    {{"tool": "shell",       "cmd": "..."}},
    {{"tool": "git",         "cmd": "status"}},
    {{"tool": "apply_patch", "diff": "unified diff text"}},
    {{"tool": "http",        "method": "GET", "url": "https://..."}},
    {{"tool": "build",       "cmd": "swift build"}}
  ]
}}
```

RULES
=====
- "thought_summary" is required; keep it concise.
- "read_files" lists relative paths you need to read (auto-executed, declared).
- "proposed_actions" lists tool calls; each requires explicit user approval.
- Available tools: shell, apply_patch, git, http, build.
- shell / build: commands run via bash in the repo root.
- git: git sub-command string, e.g. "status", "diff HEAD~1".
- apply_patch: unified diff (git-apply format).
- http: fields — method, url, optionally headers (object), body (string).
- If nothing needs to be done, return an empty proposed_actions list.
- NEVER propose actions that access paths outside the repository root.

CURRENT CONTEXT
===============
Repo root : {repo_root}
{git_context}
"""


def _build_git_context(repo_root: str) -> str:
    try:
        r = subprocess.run(
            ["git", "status", "--short", "--branch"],
            capture_output=True, text=True, cwd=repo_root,
        )
        return "Git status:\n" + (r.stdout.strip() or "(clean)")
    except Exception:
        return "Git status: (unavailable)"


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------

@click.command()
@click.version_option(__version__, prog_name="novaexec")
@click.option(
    "--provider",
    required=True,
    type=click.Choice(["ollama", "deepseek"], case_sensitive=False),
    help="LLM provider to use for this session (required, no fallback).",
)
@click.option(
    "--log-file",
    default=None,
    show_default=True,
    help=(
        "Path for the JSONL action log. "
        "Defaults to <repo_root>/.novaexec/actions.jsonl."
    ),
)
def main(provider: str, log_file: str | None) -> None:
    """NovaExec — deterministic, provider-explicit, approval-gated terminal agent."""

    # 1. Verify git repo and obtain repo root
    try:
        repo_fs = RepoFS()
    except RuntimeError as exc:
        console.print(f"[bold red]Error:[/] {exc}")
        sys.exit(1)

    # 2. Instantiate provider (fails hard if env vars are missing)
    ProviderClass = _PROVIDER_MAP[provider.lower()]
    try:
        llm = ProviderClass()
    except EnvironmentError as exc:
        console.print(f"[bold red]Provider configuration error:[/] {exc}")
        sys.exit(1)

    # 3. Set up logger
    if log_file is None:
        log_dir = os.path.join(repo_fs.repo_root, ".novaexec")
        log_file = os.path.join(log_dir, "actions.jsonl")
    else:
        log_dir = os.path.dirname(os.path.abspath(log_file))
        if log_dir:
            os.makedirs(log_dir, exist_ok=True)
    logger = ActionLogger(log_file)

    # 4. Set up tool runner
    runner = ToolRunner(repo_fs, logger, console)

    # 5. Print session header
    _print_header(provider, llm.model, llm.endpoint, repo_fs.repo_root, log_file)

    # 6. Seed conversation with system prompt
    git_ctx = _build_git_context(repo_fs.repo_root)
    system_prompt = _SYSTEM_PROMPT_TEMPLATE.format(
        repo_root=repo_fs.repo_root,
        git_context=git_ctx,
    )
    messages: list[dict[str, str]] = [
        {"role": "system", "content": system_prompt}
    ]

    # 7. REPL loop
    while True:
        try:
            user_input = Prompt.ask("\n[bold green]You[/]")
        except (EOFError, KeyboardInterrupt):
            console.print("\n[dim]Goodbye.[/]")
            break

        if user_input.strip().lower() in ("exit", "quit", "q"):
            console.print("[dim]Goodbye.[/]")
            break

        if not user_input.strip():
            continue

        messages.append({"role": "user", "content": user_input})

        # Per-turn provider reminder in the UI
        console.print(
            f"\n[dim]→ {provider.upper()} | model: {llm.model} | endpoint: {llm.endpoint}[/]"
        )

        # Query provider — no fallback, no retry across providers
        try:
            with console.status("[dim]Thinking…[/]"):
                response_text = llm.chat(messages)
        except Exception as exc:
            console.print(
                f"\n[bold red]Provider error ({provider.upper()}):[/] {exc}\n"
                "[dim]Session stopped. Restart with the same provider to continue.[/]"
            )
            break

        messages.append({"role": "assistant", "content": response_text})

        # Parse JSON response
        try:
            response = parse_model_response(response_text)
        except ValueError as exc:
            console.print(f"[bold red]Protocol error:[/] {exc}")
            console.print(f"[dim]Raw response:[/]\n{response_text}")
            continue

        # Show thought summary
        thought = response.get("thought_summary", "").strip()
        if thought:
            console.print(
                Panel(thought, title="[bold blue]Agent[/]", border_style="blue")
            )

        # Auto-read declared files (declared, not hidden)
        read_files: list[str] = response.get("read_files") or []
        if read_files:
            console.print("\n[bold]Files read this turn:[/]")
        for path in read_files:
            try:
                content = repo_fs.read_file(path)
                console.print(f"  [green]✓[/] {path}")
                messages.append(
                    {
                        "role": "user",
                        "content": f"[File read: {path}]\n```\n{content}\n```",
                    }
                )
            except (ValueError, FileNotFoundError, IsADirectoryError) as exc:
                console.print(f"  [red]✗[/] {path} — {exc}")

        # Execute proposed actions (approval-gated)
        proposed: list[dict] = response.get("proposed_actions") or []
        if proposed:
            runner.execute_actions(proposed, messages)


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _print_header(
    provider: str,
    model: str,
    endpoint: str,
    repo_root: str,
    log_file: str,
) -> None:
    console.print(
        Panel(
            f"[bold cyan]NovaExec[/] v{__version__}\n\n"
            f"  Repo     : [green]{repo_root}[/]\n"
            f"  Provider : [yellow]{provider.upper()}[/]\n"
            f"  Model    : [yellow]{model}[/]\n"
            f"  Endpoint : [yellow]{endpoint}[/]\n"
            f"  Log file : [dim]{log_file}[/]\n\n"
            "[dim]Type your request, or 'exit' / 'quit' to leave.[/]",
            title="[bold cyan]NovaExec — approval-gated terminal agent[/]",
            border_style="cyan",
        )
    )
