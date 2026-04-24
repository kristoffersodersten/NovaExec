# NovaExec
A deterministic CLI agent for controlled execution.  Runs with explicit provider selection (Ollama / DeepSeek), approval-gated tools, and fully transparent behavior. No fallback, no hidden actions.

## Overview

NovaExec is a Python CLI terminal agent that gives you a **Warp-style agentic experience** without proprietary lock-in or autonomous execution.  Every tool call — shell command, file patch, git operation, HTTP request, or build — is shown in full and requires your explicit approval before it runs.

Key properties:
- **One provider per session** — chosen explicitly via `--provider`, printed in the UI header every turn.  No auto-switching, no fallback.
- **Approval gate on every action** — the model *proposes*, you *approve* (or decline).  Nothing runs silently.
- **No command mutation** — what you see is exactly what runs.
- **Per-repo operation** — NovaExec refuses to start outside a git repository; all file access is confined to that repo root.
- **Full audit log** — every action (approved or declined) is appended to a JSONL log.

---

## Installation

```bash
# From the repository root
pip install -e .
```

For development (includes pytest):
```bash
pip install -e ".[dev]"
```

---

## Configuration

### Ollama (primary)

```bash
export OLLAMA_BASE_URL="http://localhost:11434"   # or your cloud Ollama URL
export OLLAMA_MODEL="llama3.1:70b"
```

NovaExec calls the native Ollama `/api/chat` endpoint (non-streaming).

### DeepSeek (secondary)

```bash
export DEEPSEEK_API_KEY="sk-..."
export DEEPSEEK_MODEL="deepseek-chat"             # optional; default: deepseek-chat
```

NovaExec calls `https://api.deepseek.com/v1/chat/completions` (OpenAI-compatible).

> **ChatGPT Pro** remains manual / out-of-band and is intentionally not integrated.

---

## Usage

```bash
# Run from inside a git repository
cd /path/to/your/repo

novaexec --provider ollama
# or
novaexec --provider deepseek

# Custom log file location
novaexec --provider ollama --log-file /tmp/session.jsonl
```

If the required environment variables are not set, NovaExec exits immediately with a clear error — it never falls back to another provider.

---

## How Approvals Work

Each model turn follows this flow:

```
User message
    └─► Provider (Ollama or DeepSeek)
            └─► JSON response parsed
                    ├─ thought_summary   → shown in the UI
                    ├─ read_files        → auto-read, declared to the user
                    └─ proposed_actions  → each shown in full, then:
                            [Approve? y/N]
                            └─ y → execute exactly as shown, log result
                            └─ N → skip, log decision
```

### What you see before approving

**Shell command:**
```
╭─ Proposed action · shell ──────────────────────────────────╮
│  $ pytest -q                                                 │
│  cwd: /home/user/myrepo                                     │
╰─────────────────────────────────────────────────────────────╯
  Execute shell? [y/N]:
```

**Patch:**
```
╭─ Proposed action · apply_patch ────────────────────────────╮
│  diff --git a/src/app.py b/src/app.py                       │
│  --- a/src/app.py                                           │
│  +++ b/src/app.py                                           │
│  @@ -10,3 +10,3 @@                                          │
│  -    return None                                           │
│  +    return ""                                             │
╰─────────────────────────────────────────────────────────────╯
  ✓ git apply --check passed
  Execute apply_patch? [y/N]:
```

After a patch is applied, NovaExec automatically shows `git status --porcelain` and the list of changed files.

---

## Security Model

### Repo confinement

All file reads and patch paths are resolved through `RepoFS`, which:

1. Calls `git rev-parse --show-toplevel` to determine the repo root.
2. Resolves every path to its `realpath` (resolving all symlinks).
3. Checks that the result starts with the repo root.
4. Rejects paths that escape via `..`, absolute paths outside the root, or symlinks that resolve outside the root.

### Patch safety

Before presenting a patch for approval, NovaExec:

1. Extracts all file paths from `diff --git` headers and `+++` lines.
2. Validates every path via `RepoFS.resolve_path` — rejects on escape.
3. Runs `git apply --check` (dry-run) — rejects if the patch would fail.
4. Only then asks for approval and applies.

### No autonomous execution

- The model cannot execute anything on its own.  It only emits JSON.
- The runner parses that JSON, validates it, and waits for your `y` before doing anything.
- No background threads, no daemons, no hidden network calls.

### Audit log

Every action is appended to `<repo_root>/.novaexec/actions.jsonl` (or `--log-file`) with:

```jsonc
{
  "timestamp": "2026-04-24T08:00:00Z",
  "tool": "shell",
  "cwd": "/home/user/myrepo",
  "content_hash": "sha256:...",
  "content_preview": "pytest -q",
  "approved": true,
  "exit_code": 0,
  "stdout": "...",
  "stderr": ""
}
```

Declined actions are also logged (`"approved": false`, `exit_code` is `null`).

---

## Tool Reference

| Tool | Required fields | Description |
|------|----------------|-------------|
| `shell` | `cmd` | Run an arbitrary bash command in the repo root. |
| `apply_patch` | `diff` | Apply a unified diff (`git apply` format). Full path validation and dry-run check before approval. |
| `git` | `cmd` | Run a git sub-command, e.g. `"status"` or `"diff HEAD~1"`. |
| `http` | `method`, `url` | HTTP request via `curl`.  Optional: `headers` (object), `body` (string). |
| `build` | `cmd` | Run a build/test command (`xcodebuild`, `swift build`, `pytest`, linters, etc.). |

---

## JSON Wire Protocol

The model is instructed to reply with exactly one JSON object:

```json
{
  "thought_summary": "Brief explanation shown to the user",
  "read_files": ["relative/path/to/file"],
  "proposed_actions": [
    {"tool": "shell", "cmd": "pytest -q"},
    {"tool": "git",   "cmd": "status"},
    {"tool": "apply_patch", "diff": "--- a/f.py\n+++ b/f.py\n..."},
    {"tool": "http",  "method": "GET", "url": "https://api.example.com/ping"},
    {"tool": "build", "cmd": "swift build"}
  ]
}
```

All keys are optional.  `parse_model_response()` validates the structure and raises `ValueError` with a human-readable message on any protocol violation.

---

## Project Structure

```
novaexec/
├── cli.py            CLI entry point and REPL loop
├── protocol.py       JSON wire-protocol parser and validator
├── repo_fs.py        Repo-root confinement and symlink-escape rejection
├── action_log.py     Append-only JSONL action logger
├── providers/
│   ├── base.py       Abstract provider interface
│   ├── ollama.py     Ollama /api/chat provider
│   └── deepseek.py   DeepSeek /v1/chat/completions provider
└── tools/
    └── runner.py     Approval-gated tool execution (all 5 tools)
tests/
├── test_repo_fs.py   Path confinement + symlink-escape tests
├── test_protocol.py  JSON protocol validation tests
└── test_tools.py     Patch path validation tests
```

---

## Running Tests

```bash
pytest tests/ -v
```

All tests mock `subprocess.run` — no real git repo or network access required.

---

## Environment Variables Summary

| Variable | Provider | Required | Description |
|----------|----------|----------|-------------|
| `OLLAMA_BASE_URL` | ollama | ✅ | Base URL of the Ollama server |
| `OLLAMA_MODEL` | ollama | ✅ | Model name (e.g. `llama3.1:70b`) |
| `DEEPSEEK_API_KEY` | deepseek | ✅ | DeepSeek API key |
| `DEEPSEEK_MODEL` | deepseek | — | Model name (default: `deepseek-chat`) |

