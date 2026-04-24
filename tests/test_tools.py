"""
Tests for patch path validation in ToolRunner.

These tests verify that patches touching files outside the repo root are
rejected, including path traversal and symlink escapes.
"""

import os
import sys
import tempfile
from unittest.mock import MagicMock, patch

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from novaexec.repo_fs import RepoFS
from novaexec.action_log import ActionLogger
from novaexec.tools.runner import ToolRunner


# ---------------------------------------------------------------------------
# Fixtures
# ---------------------------------------------------------------------------


@pytest.fixture()
def tmp_repo(tmp_path):
    repo = tmp_path / "repo"
    repo.mkdir()
    return repo


@pytest.fixture()
def fs(tmp_repo):
    with patch("subprocess.run") as mock_run:
        r = MagicMock()
        r.returncode = 0
        r.stdout = str(tmp_repo) + "\n"
        r.stderr = ""
        mock_run.return_value = r
        return RepoFS()


@pytest.fixture()
def runner(tmp_repo, fs):
    log_path = str(tmp_repo / "actions.jsonl")
    logger = ActionLogger(log_path)
    from rich.console import Console
    console = Console()
    return ToolRunner(repo_fs=fs, logger=logger, console=console)


# ---------------------------------------------------------------------------
# _validate_patch_paths — happy path
# ---------------------------------------------------------------------------


class TestPatchPathsAllowed:
    def test_simple_file_in_root(self, runner):
        diff = (
            "diff --git a/README.md b/README.md\n"
            "--- a/README.md\n"
            "+++ b/README.md\n"
            "@@ -1 +1 @@\n"
            "-old\n"
            "+new\n"
        )
        paths = runner._validate_patch_paths(diff)
        assert "README.md" in paths

    def test_nested_file(self, runner):
        diff = (
            "diff --git a/src/main.py b/src/main.py\n"
            "--- a/src/main.py\n"
            "+++ b/src/main.py\n"
            "@@ -1 +1 @@\n"
            "-x\n"
            "+y\n"
        )
        paths = runner._validate_patch_paths(diff)
        assert "src/main.py" in paths

    def test_dev_null_ignored(self, runner):
        diff = (
            "diff --git a/new.txt b/new.txt\n"
            "new file mode 100644\n"
            "--- /dev/null\n"
            "+++ b/new.txt\n"
            "@@ -0,0 +1 @@\n"
            "+hello\n"
        )
        paths = runner._validate_patch_paths(diff)
        assert "/dev/null" not in paths
        assert "new.txt" in paths


# ---------------------------------------------------------------------------
# _validate_patch_paths — rejection
# ---------------------------------------------------------------------------


class TestPatchPathsRejected:
    def test_path_traversal_in_git_header(self, runner):
        diff = (
            "diff --git a/../../etc/passwd b/../../etc/passwd\n"
            "--- a/../../etc/passwd\n"
            "+++ b/../../etc/passwd\n"
        )
        with pytest.raises(ValueError, match="escapes repository root"):
            runner._validate_patch_paths(diff)

    def test_path_traversal_in_plus_line(self, runner):
        diff = (
            "--- a/ok.py\n"
            "+++ b/../../../etc/cron.d/evil\n"
            "@@ -1 +1 @@\n"
            "+evil\n"
        )
        with pytest.raises(ValueError, match="escapes repository root"):
            runner._validate_patch_paths(diff)

    def test_absolute_path_in_git_header(self, runner):
        diff = (
            "diff --git a//etc/passwd b//etc/passwd\n"
            "--- a//etc/passwd\n"
            "+++ b//etc/passwd\n"
        )
        with pytest.raises(ValueError, match="escapes repository root"):
            runner._validate_patch_paths(diff)

    def test_symlink_escape_via_patch(self, runner, tmp_repo):
        # Simulate a symlink inside repo that points outside
        outside = tmp_repo.parent / "outside.txt"
        outside.write_text("secret")
        link = tmp_repo / "link.txt"
        link.symlink_to(outside)

        diff = (
            "diff --git a/link.txt b/link.txt\n"
            "--- a/link.txt\n"
            "+++ b/link.txt\n"
            "@@ -1 +1 @@\n"
            "-secret\n"
            "+evil\n"
        )
        with pytest.raises(ValueError, match="escapes repository root"):
            runner._validate_patch_paths(diff)


# ---------------------------------------------------------------------------
# _handle_apply_patch — path rejection logs and returns error message
# ---------------------------------------------------------------------------


class TestHandleApplyPatchRejection:
    def test_rejected_patch_is_logged(self, runner, tmp_repo):
        diff = (
            "diff --git a/../../etc/passwd b/../../etc/passwd\n"
            "--- a/../../etc/passwd\n"
            "+++ b/../../etc/passwd\n"
        )
        result = runner._handle_apply_patch({"tool": "apply_patch", "diff": diff})
        assert result is not None
        assert "REJECTED" in result

        log_path = str(tmp_repo / "actions.jsonl")
        import json
        with open(log_path) as f:
            entry = json.loads(f.readline())
        assert entry["tool"] == "apply_patch"
        assert entry["approved"] is False
        assert "rejection_reason" in entry

    def test_missing_diff_returns_none(self, runner):
        result = runner._handle_apply_patch({"tool": "apply_patch", "diff": ""})
        assert result is None
