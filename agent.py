import json
import re
from dataclasses import dataclass, field
from typing import List

from config import DeepSeekConfig, OllamaConfig, ProviderConfig
import executor
import providers.deepseek as deepseek_provider
import providers.ollama as ollama_provider

# Matches ```tool_call … ``` blocks in LLM output
_TOOL_CALL_RE = re.compile(r"```tool_call\s*\n(.*?)```", re.DOTALL)

_SYSTEM_PROMPT = """\
You are NovaExec, a minimal deterministic CLI agent.

Rules:
- NEVER claim to have executed a command unless you have received its output.
- ALWAYS explain what you intend to do before proposing tool calls.
- Propose tool calls using the format below; the user must approve each one.

Available tools:

1. shell — execute a shell command
   {"tool": "shell", "args": {"command": "<cmd>", "cwd": "<optional_dir>"}}

2. git — run a git command
   {"tool": "git", "args": {"args": ["log", "--oneline"], "cwd": "<optional_dir>"}}

3. http — make an HTTP request
   {"tool": "http", "args": {"method": "GET", "url": "<url>", "headers": {}, "body": "<optional>"}}

4. patch — apply a unified diff to a file (path relative to repo root)
   {"tool": "patch", "args": {"path": "<relative_path>", "diff": "<unified_diff>"}}

To propose a tool call wrap JSON in a tool_call code block:

```tool_call
{"tool": "<name>", "args": {...}}
```

You may include multiple tool_call blocks in one reply.
"""


@dataclass
class AgentResponse:
    text: str = ""
    tool_calls: List[dict] = field(default_factory=list)


class Agent:
    def __init__(self, config: ProviderConfig, repo_root: str = ".") -> None:
        self.config = config
        self.repo_root = repo_root
        self.history: List[dict] = []

    # ------------------------------------------------------------------
    # Public API
    # ------------------------------------------------------------------

    def reset(self) -> None:
        """Clear conversation history."""
        self.history.clear()

    def chat(self, user_message: str) -> AgentResponse:
        """Send a user message, return parsed AgentResponse (text + tool_calls)."""
        self.history.append({"role": "user", "content": user_message})
        content = self._call_provider()
        self.history.append({"role": "assistant", "content": content})
        return self._parse(content)

    def execute(self, tool_calls: List[dict]) -> List[dict]:
        """Execute a list of approved tool calls and return their log entries."""
        return [executor.execute(tc, self.repo_root) for tc in tool_calls]

    def report_results(self, results: List[dict]) -> AgentResponse:
        """Feed execution results back to the LLM and return its follow-up response."""
        parts = []
        for r in results:
            parts.append(
                f"Tool: {r['tool']}\n"
                f"Command: {r['command']}\n"
                f"Exit code: {r['exit_code']}\n"
                f"stdout:\n{r['stdout']}\n"
                f"stderr:\n{r['stderr']}"
            )
        result_message = "Tool execution results:\n\n" + "\n---\n".join(parts)
        self.history.append({"role": "user", "content": result_message})
        content = self._call_provider()
        self.history.append({"role": "assistant", "content": content})
        return self._parse(content)

    def cancel(self) -> None:
        """Record that the user declined the proposed tool calls."""
        self.history.append({"role": "user", "content": "I declined the tool execution."})

    # ------------------------------------------------------------------
    # Internal helpers
    # ------------------------------------------------------------------

    def _call_provider(self) -> str:
        messages = [{"role": "system", "content": _SYSTEM_PROMPT}] + self.history
        if isinstance(self.config, OllamaConfig):
            return ollama_provider.chat(self.config, messages)
        if isinstance(self.config, DeepSeekConfig):
            return deepseek_provider.chat(self.config, messages)
        raise ValueError(f"Unknown provider config type: {type(self.config)}")

    @staticmethod
    def _parse(content: str) -> AgentResponse:
        tool_calls = []
        for match in _TOOL_CALL_RE.finditer(content):
            raw = match.group(1).strip()
            try:
                tc = json.loads(raw)
                tool_calls.append(tc)
            except json.JSONDecodeError as exc:
                print(f"[agent] Warning: could not parse tool_call block: {exc} — raw: {raw!r}")
        text = _TOOL_CALL_RE.sub("", content).strip()
        return AgentResponse(text=text, tool_calls=tool_calls)
