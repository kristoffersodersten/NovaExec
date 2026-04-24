NAME = "shell"
DESCRIPTION = "Execute a shell command in a subprocess."
SCHEMA = {
    "tool": "shell",
    "args": {
        "command": "(string) Shell command to run",
        "cwd": "(string, optional) Working directory",
    },
}


def describe() -> dict:
    return SCHEMA
