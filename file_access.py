from pathlib import Path
from typing import Dict, List


def read_file(path: str, repo_root: str) -> str:
    """Read a single file within the repo root.

    Prints ``Files read: <absolute_path>`` to stdout before returning content.
    Raises ``ValueError`` on path-traversal attempts.
    """
    repo = Path(repo_root).resolve()
    target = (repo / path).resolve()

    # Prevent path traversal outside repo
    try:
        target.relative_to(repo)
    except ValueError:
        raise ValueError(
            f"Path escape denied: {path!r} is outside repo root {repo!r}"
        )

    if not target.exists():
        raise FileNotFoundError(f"File not found: {target}")
    if not target.is_file():
        raise IsADirectoryError(f"Not a file: {target}")

    content = target.read_text(encoding="utf-8", errors="replace")
    print(f"Files read: {target}")
    return content


def read_files(paths: List[str], repo_root: str) -> Dict[str, str]:
    """Read multiple files within the repo root.

    Returns a dict mapping each path to its content (or an error string).
    Each successfully read file is printed to stdout via ``read_file``.
    """
    results: Dict[str, str] = {}
    for path in paths:
        try:
            results[path] = read_file(path, repo_root)
        except Exception as exc:
            results[path] = f"[Error: {exc}]"
    return results
