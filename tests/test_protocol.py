"""
Tests for the NovaExec JSON wire protocol parser.
"""

import sys
import os

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from novaexec.protocol import parse_model_response


# ---------------------------------------------------------------------------
# Valid responses
# ---------------------------------------------------------------------------


class TestValidResponses:
    def test_bare_json_minimal(self):
        text = '{"thought_summary": "nothing to do"}'
        result = parse_model_response(text)
        assert result["thought_summary"] == "nothing to do"

    def test_json_code_block(self):
        text = '```json\n{"thought_summary": "ok", "read_files": [], "proposed_actions": []}\n```'
        result = parse_model_response(text)
        assert result["thought_summary"] == "ok"
        assert result["read_files"] == []
        assert result["proposed_actions"] == []

    def test_unlabelled_code_block(self):
        text = '```\n{"thought_summary": "test"}\n```'
        result = parse_model_response(text)
        assert result["thought_summary"] == "test"

    def test_all_tools_present(self):
        import json
        text = json.dumps({
            "thought_summary": "multi-tool",
            "proposed_actions": [
                {"tool": "shell", "cmd": "ls"},
                {"tool": "git", "cmd": "status"},
                {"tool": "apply_patch", "diff": "--- a/f\n+++ b/f\n"},
                {"tool": "http", "method": "GET", "url": "https://example.com"},
                {"tool": "build", "cmd": "pytest"},
            ],
        })
        result = parse_model_response(text)
        tools = [a["tool"] for a in result["proposed_actions"]]
        assert set(tools) == {"shell", "git", "apply_patch", "http", "build"}

    def test_read_files_list(self):
        text = '{"thought_summary": "r", "read_files": ["src/main.py", "README.md"]}'
        result = parse_model_response(text)
        assert result["read_files"] == ["src/main.py", "README.md"]

    def test_json_embedded_in_prose(self):
        text = 'Sure! Here is my plan:\n{"thought_summary": "plan"}\nHope that helps.'
        result = parse_model_response(text)
        assert result["thought_summary"] == "plan"


# ---------------------------------------------------------------------------
# Invalid / malformed responses
# ---------------------------------------------------------------------------


class TestInvalidResponses:
    def test_no_json_raises(self):
        with pytest.raises(ValueError, match="No JSON object found"):
            parse_model_response("I cannot help with that.")

    def test_malformed_json_raises(self):
        with pytest.raises(ValueError, match="Malformed JSON"):
            parse_model_response('{"key": invalid_value}')

    def test_json_array_raises(self):
        with pytest.raises(ValueError, match="JSON object"):
            parse_model_response("[1, 2, 3]")

    def test_read_files_not_list_raises(self):
        with pytest.raises(ValueError, match="'read_files' must be a JSON array"):
            parse_model_response('{"thought_summary": "x", "read_files": "file.py"}')

    def test_read_files_non_string_item_raises(self):
        with pytest.raises(ValueError, match="must be a string path"):
            parse_model_response('{"thought_summary": "x", "read_files": [123]}')

    def test_proposed_actions_not_list_raises(self):
        with pytest.raises(ValueError, match="'proposed_actions' must be a JSON array"):
            parse_model_response('{"thought_summary": "x", "proposed_actions": {}}')

    def test_action_missing_tool_raises(self):
        with pytest.raises(ValueError, match="missing the required 'tool' key"):
            parse_model_response('{"proposed_actions": [{"cmd": "ls"}]}')

    def test_action_unknown_tool_raises(self):
        with pytest.raises(ValueError, match="unknown tool"):
            parse_model_response(
                '{"proposed_actions": [{"tool": "rm_rf", "cmd": "rm -rf /"}]}'
            )

    def test_action_not_object_raises(self):
        with pytest.raises(ValueError, match="must be a JSON object"):
            parse_model_response('{"proposed_actions": ["shell"]}')
