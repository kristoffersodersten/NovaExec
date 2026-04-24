import argparse
import json
import sys

from rich.console import Console
from rich.markdown import Markdown
from rich.panel import Panel
from rich.prompt import Confirm, Prompt
from rich.syntax import Syntax

import config as cfg
from agent import Agent, AgentResponse

console = Console()


# ---------------------------------------------------------------------------
# CLI argument parsing
# ---------------------------------------------------------------------------

def _parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        prog="novaexec",
        description="NovaExec — minimal deterministic CLI agent",
    )
    parser.add_argument(
        "--provider",
        required=True,
        choices=["ollama", "deepseek"],
        help="LLM provider to use",
    )
    parser.add_argument("--model", help="Model name (overrides provider default)")
    parser.add_argument(
        "--base-url",
        default="http://localhost:11434",
        help="Base URL for Ollama (default: http://localhost:11434)",
    )
    parser.add_argument("--api-key", help="API key for DeepSeek")
    parser.add_argument(
        "--repo",
        default=".",
        help="Repo root directory for file access (default: current directory)",
    )
    return parser.parse_args()


def _build_config(args: argparse.Namespace) -> cfg.ProviderConfig:
    if args.provider == "ollama":
        return cfg.OllamaConfig(
            base_url=args.base_url,
            model=args.model or "llama3",
        )
    if args.provider == "deepseek":
        if not args.api_key:
            console.print("[red]Error:[/red] --api-key is required for DeepSeek")
            sys.exit(1)
        return cfg.DeepSeekConfig(
            api_key=args.api_key,
            model=args.model or "deepseek-chat",
        )
    console.print(f"[red]Error:[/red] Unknown provider: {args.provider!r}")
    sys.exit(1)


# ---------------------------------------------------------------------------
# Rich display helpers
# ---------------------------------------------------------------------------

def _show_tool_call(tc: dict, index: int, total: int) -> None:
    body = json.dumps(tc, indent=2)
    console.print(
        Panel(
            Syntax(body, "json", theme="monokai"),
            title=f"[yellow]Proposed Tool Call {index}/{total}[/yellow]",
            border_style="yellow",
        )
    )


def _show_result(tc: dict, result: dict) -> None:
    exit_code = result["exit_code"]
    status = "[green]✓[/green]" if exit_code == 0 else "[red]✗[/red]"
    lines = [
        f"{status} Exit code: {exit_code}",
        f"[dim]Command:[/dim] {result['command']}",
    ]
    if result["stdout"].strip():
        lines.append(f"\n[bold]stdout:[/bold]\n{result['stdout'].rstrip()}")
    if result["stderr"].strip():
        lines.append(f"\n[bold]stderr:[/bold]\n{result['stderr'].rstrip()}")
    console.print(
        Panel(
            "\n".join(lines),
            title=f"[cyan]Result: {tc['tool']}[/cyan]",
            border_style="cyan",
        )
    )


_MAX_FOLLOWUP_DEPTH = 2


def _handle_response(agent: Agent, response: AgentResponse, _depth: int = 0) -> None:
    if response.text:
        console.print(Markdown(response.text))

    if not response.tool_calls:
        return

    total = len(response.tool_calls)
    for i, tc in enumerate(response.tool_calls, 1):
        _show_tool_call(tc, i, total)

    if not Confirm.ask("[yellow]Execute these tool calls?[/yellow]", default=False):
        console.print("[dim]Tool execution declined.[/dim]")
        agent.cancel()
        return

    results = agent.execute(response.tool_calls)
    for tc, result in zip(response.tool_calls, results):
        _show_result(tc, result)

    try:
        followup = agent.report_results(results)
    except Exception as exc:
        console.print(f"[red]Provider error (follow-up):[/red] {exc}")
        return

    if followup.text:
        console.print(Markdown(followup.text))
    if followup.tool_calls:
        if _depth >= _MAX_FOLLOWUP_DEPTH:
            console.print(
                "[dim]Further tool calls proposed — type your next message to continue.[/dim]"
            )
        else:
            _handle_response(agent, followup, _depth=_depth + 1)


# ---------------------------------------------------------------------------
# REPL
# ---------------------------------------------------------------------------

def _repl(agent: Agent) -> None:
    while True:
        try:
            user_input = Prompt.ask("\n[bold green]>[/bold green]")
        except (EOFError, KeyboardInterrupt):
            console.print("\n[dim]Exiting.[/dim]")
            break

        user_input = user_input.strip()
        if not user_input:
            continue

        if user_input in ("/exit", "/quit", "exit", "quit"):
            console.print("[dim]Goodbye.[/dim]")
            break

        if user_input == "/clear":
            agent.reset()
            console.print("[dim]Conversation cleared.[/dim]")
            continue

        try:
            response = agent.chat(user_input)
        except Exception as exc:
            console.print(f"[red]Provider error:[/red] {exc}")
            continue

        _handle_response(agent, response)


# ---------------------------------------------------------------------------
# Entrypoint
# ---------------------------------------------------------------------------

def main() -> None:
    args = _parse_args()
    provider_cfg = _build_config(args)
    agent = Agent(provider_cfg, repo_root=args.repo)

    console.print(
        Panel(
            f"[bold]NovaExec[/bold]  |  "
            f"Provider: [cyan]{args.provider}[/cyan]  |  "
            f"Model: [cyan]{provider_cfg.model}[/cyan]\n"
            "[dim]Commands: /clear · /exit · /quit[/dim]",
            border_style="blue",
        )
    )

    _repl(agent)


if __name__ == "__main__":
    main()
