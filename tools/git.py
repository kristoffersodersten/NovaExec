NAME = "git"
DESCRIPTION = "Run a git command."
SCHEMA = {
    "tool": "git",
    "args": {
        "args": '(list of strings) Git arguments, e.g. ["log", "--oneline", "-5"]',
        "cwd": "(string, optional) Repository directory",
    },
}


def describe() -> dict:
    return SCHEMA
