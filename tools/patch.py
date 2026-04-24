NAME = "patch"
DESCRIPTION = "Apply a unified diff patch to a file within the repo."
SCHEMA = {
    "tool": "patch",
    "args": {
        "path": "(string) File path relative to repo root",
        "diff": "(string) Unified diff content",
    },
}


def describe() -> dict:
    return SCHEMA
