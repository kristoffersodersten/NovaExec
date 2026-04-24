"""
JSON wire-protocol parsing and validation for NovaExec.

The model is instructed to reply *only* with a JSON object matching:

    {
        "thought_summary": "<free text shown to user>",
        "read_files":       ["relative/path", ...],
        "proposed_actions": [
            {"tool": "shell",       "cmd": "..."},
            {"tool": "git",         "cmd": "status"},
            {"tool": "apply_patch", "diff": "unified diff text"},
            {"tool": "http",        "method": "GET", "url": "https://..."},
            {"tool": "build",       "cmd": "swift build"}
        ]
    }

All keys are optional; ``parse_model_response`` validates structure and
returns the dict, or raises ``ValueError`` with a human-readable message.
"""

import json
import re
from typing import Any

VALID_TOOLS: frozenset[str] = frozenset(
    {"shell", "apply_patch", "git", "http", "build"}
)


def parse_model_response(text: str) -> dict[str, Any]:
    """Extract and validate the JSON block from the model's reply.

    The model may wrap the JSON in a fenced code block (```json … ```) or
    return bare JSON.  Both forms are accepted.

    Raises:
        ValueError: if no JSON is found, if JSON is malformed, or if the
            structure violates the protocol schema.
    """
    json_text = _extract_json(text)

    try:
        data = json.loads(json_text)
    except json.JSONDecodeError as exc:
        raise ValueError(f"Malformed JSON in model response: {exc}") from exc

    if not isinstance(data, dict):
        raise ValueError("Model response must be a JSON object ({…}).")

    _validate_read_files(data)
    _validate_proposed_actions(data)

    return data


# ---------------------------------------------------------------------------
# Internal helpers
# ---------------------------------------------------------------------------


def _extract_json(text: str) -> str:
    """Return the raw JSON string from *text*.

    Tries a fenced code block (```json … ```) first, then a bare ``{…}``.
    """
    # Fenced code block: ```json … ``` or ``` … ```
    block = re.search(r"```(?:json)?\s*(\{.*?\})\s*```", text, re.DOTALL)
    if block:
        return block.group(1)

    # Bare JSON object
    bare = re.search(r"\{.*\}", text, re.DOTALL)
    if bare:
        return bare.group(0)

    raise ValueError(
        "No JSON object found in model response. "
        "The model must reply with a single JSON object."
    )


def _validate_read_files(data: dict[str, Any]) -> None:
    if "read_files" not in data:
        return
    if not isinstance(data["read_files"], list):
        raise ValueError("'read_files' must be a JSON array.")
    for item in data["read_files"]:
        if not isinstance(item, str):
            raise ValueError("Each entry in 'read_files' must be a string path.")


def _validate_proposed_actions(data: dict[str, Any]) -> None:
    if "proposed_actions" not in data:
        return
    if not isinstance(data["proposed_actions"], list):
        raise ValueError("'proposed_actions' must be a JSON array.")
    for idx, action in enumerate(data["proposed_actions"]):
        if not isinstance(action, dict):
            raise ValueError(
                f"proposed_actions[{idx}] must be a JSON object."
            )
        if "tool" not in action:
            raise ValueError(
                f"proposed_actions[{idx}] is missing the required 'tool' key."
            )
        if action["tool"] not in VALID_TOOLS:
            raise ValueError(
                f"proposed_actions[{idx}] specifies unknown tool "
                f"'{action['tool']}'. Valid tools: {sorted(VALID_TOOLS)}."
            )
