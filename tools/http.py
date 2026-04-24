NAME = "http"
DESCRIPTION = "Make an HTTP request."
SCHEMA = {
    "tool": "http",
    "args": {
        "method": "(string) HTTP method: GET, POST, PUT, DELETE",
        "url": "(string) Target URL",
        "headers": "(dict, optional) HTTP headers",
        "body": "(string, optional) Request body",
    },
}


def describe() -> dict:
    return SCHEMA
