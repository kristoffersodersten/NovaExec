"""
Tests for RepoFS path confinement and symlink-escape rejection.

These tests mock ``subprocess.run`` so they do not require a real git repo.
"""

import os
import sys
import tempfile
from unittest.mock import MagicMock, patch

import pytest

# Ensure the package is importable from the repo root
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from novaexec.repo_fs import RepoFS


# ---------------------------------------------------------------------------
# Fixtures
# ---------------------------------------------------------------------------


@pytest.fixture()
def tmp_repo(tmp_path):
    """Create a minimal fake git repo in a temp directory."""
    repo_root = tmp_path / "repo"
    repo_root.mkdir()
    import subprocess as _sp
    _sp.run(["git", "init", str(repo_root), "-q"], check=False)
    return repo_root


@pytest.fixture()
def repo_fs(tmp_repo):
    """Return a RepoFS rooted at *tmp_repo*."""
    with patch("subprocess.run") as mock_run:
        mock_result = MagicMock()
        mock_result.returncode = 0
        mock_result.stdout = str(tmp_repo) + "\n"
        mock_result.stderr = ""
        mock_run.return_value = mock_result
        fs = RepoFS()
    return fs, tmp_repo


# ---------------------------------------------------------------------------
# Happy-path tests
# ---------------------------------------------------------------------------


class TestResolvePathAllowed:
    def test_file_in_repo_root(self, repo_fs):
        fs, root = repo_fs
        target = root / "hello.txt"
        target.write_text("hi")
        resolved = fs.resolve_path("hello.txt")
        assert resolved == str(target.resolve())

    def test_nested_file(self, repo_fs):
        fs, root = repo_fs
        sub = root / "src" / "main.py"
        sub.parent.mkdir(parents=True, exist_ok=True)
        sub.write_text("# code")
        resolved = fs.resolve_path("src/main.py")
        assert resolved == str(sub.resolve())

    def test_absolute_path_inside_repo(self, repo_fs):
        fs, root = repo_fs
        target = root / "file.txt"
        target.write_text("data")
        resolved = fs.resolve_path(str(target))
        assert resolved == str(target.resolve())


# ---------------------------------------------------------------------------
# Path-traversal rejection tests
# ---------------------------------------------------------------------------


class TestPathTraversalRejected:
    def test_double_dot_escape(self, repo_fs):
        fs, root = repo_fs
        with pytest.raises(ValueError, match="escapes repository root"):
            fs.resolve_path("../../etc/passwd")

    def test_absolute_path_outside_repo(self, repo_fs):
        fs, _ = repo_fs
        with pytest.raises(ValueError, match="escapes repository root"):
            fs.resolve_path("/etc/passwd")

    def test_leading_slash_outside_repo(self, repo_fs):
        fs, _ = repo_fs
        with pytest.raises(ValueError, match="escapes repository root"):
            fs.resolve_path("/tmp/evil")


# ---------------------------------------------------------------------------
# Symlink-escape rejection tests
# ---------------------------------------------------------------------------


class TestSymlinkEscapeRejected:
    def test_symlink_pointing_outside_repo(self, repo_fs):
        fs, root = repo_fs
        outside = root.parent / "outside.txt"
        outside.write_text("secret")
        link = root / "link.txt"
        link.symlink_to(outside)
        with pytest.raises(ValueError, match="escapes repository root"):
            fs.resolve_path("link.txt")

    def test_symlink_chain_escapes(self, repo_fs):
        fs, root = repo_fs
        outside_dir = root.parent / "outside_dir"
        outside_dir.mkdir(exist_ok=True)
        (outside_dir / "data.txt").write_text("secret")

        # Create a symlink inside repo pointing to the outside dir
        link_dir = root / "linked_dir"
        link_dir.symlink_to(outside_dir)

        with pytest.raises(ValueError, match="escapes repository root"):
            fs.resolve_path("linked_dir/data.txt")


# ---------------------------------------------------------------------------
# RepoFS.read_file tests
# ---------------------------------------------------------------------------


class TestReadFile:
    def test_read_existing_file(self, repo_fs):
        fs, root = repo_fs
        f = root / "readme.txt"
        f.write_text("hello world")
        content = fs.read_file("readme.txt")
        assert content == "hello world"

    def test_read_nonexistent_file_raises(self, repo_fs):
        fs, _ = repo_fs
        with pytest.raises(FileNotFoundError):
            fs.read_file("nonexistent.txt")

    def test_read_directory_raises(self, repo_fs):
        fs, root = repo_fs
        (root / "subdir").mkdir()
        with pytest.raises(ValueError, match="Not a regular file"):
            fs.read_file("subdir")

    def test_read_outside_repo_raises(self, repo_fs):
        fs, _ = repo_fs
        with pytest.raises(ValueError, match="escapes repository root"):
            fs.read_file("../../etc/hostname")


# ---------------------------------------------------------------------------
# Not-in-repo error
# ---------------------------------------------------------------------------


class TestNotInRepo:
    def test_raises_when_not_in_repo(self):
        with patch("subprocess.run") as mock_run:
            mock_result = MagicMock()
            mock_result.returncode = 128
            mock_result.stdout = ""
            mock_result.stderr = "not a git repository"
            mock_run.return_value = mock_result
            with pytest.raises(RuntimeError, match="git repository"):
                RepoFS()
