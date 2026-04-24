"""
Repo-root filesystem confinement for NovaExec.

All file reads must go through RepoFS to enforce:
- Path stays within the git repository root
- No path traversal via '..'
- No symlink escapes (realpath check)
"""

import os
import subprocess


class RepoFS:
    """Filesystem helper strictly confined to a single git repository."""

    def __init__(self) -> None:
        self.repo_root = self._get_repo_root()

    # ------------------------------------------------------------------
    # Initialisation
    # ------------------------------------------------------------------

    def _get_repo_root(self) -> str:
        result = subprocess.run(
            ["git", "rev-parse", "--show-toplevel"],
            capture_output=True,
            text=True,
        )
        if result.returncode != 0:
            raise RuntimeError(
                "Not inside a git repository. "
                "NovaExec must be run from within a git repository.\n"
                f"git error: {result.stderr.strip()}"
            )
        return result.stdout.strip()

    # ------------------------------------------------------------------
    # Path resolution
    # ------------------------------------------------------------------

    def resolve_path(self, path: str) -> str:
        """Resolve *path* to an absolute path inside the repo root.

        Raises ``ValueError`` if the resolved path escapes the repo root
        (absolute paths that point outside, ``..`` traversal, or symlinks
        that lead outside).
        """
        if os.path.isabs(path):
            candidate = path
        else:
            candidate = os.path.join(self.repo_root, path)

        # Resolve all symlinks so we can do a prefix check
        real_path = os.path.realpath(candidate)
        real_root = os.path.realpath(self.repo_root)

        if not (real_path == real_root or real_path.startswith(real_root + os.sep)):
            raise ValueError(
                f"Path '{path}' escapes repository root "
                "(path traversal or symlink escape rejected)."
            )

        return real_path

    # ------------------------------------------------------------------
    # File access
    # ------------------------------------------------------------------

    def read_file(self, path: str) -> str:
        """Read *path* (relative to repo root) and return its text content.

        Raises:
            ValueError: path escapes repo root.
            FileNotFoundError: file does not exist.
            ValueError: path exists but is not a regular file.
        """
        real_path = self.resolve_path(path)

        if not os.path.exists(real_path):
            raise FileNotFoundError(f"File not found: {path}")

        if not os.path.isfile(real_path):
            raise ValueError(f"Not a regular file: {path}")

        with open(real_path, encoding="utf-8", errors="replace") as fh:
            return fh.read()

    # ------------------------------------------------------------------
    # Helpers
    # ------------------------------------------------------------------

    def relative_path(self, abs_path: str) -> str:
        """Return *abs_path* relative to the repo root."""
        return os.path.relpath(abs_path, self.repo_root)
