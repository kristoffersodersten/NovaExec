"""
Ollama provider for NovaExec.

Uses the native Ollama ``/api/chat`` endpoint (non-streaming).
Cloud-hosted or self-hosted Ollama servers are both supported.

Required environment variables
--------------------------------
OLLAMA_BASE_URL   Base URL of the Ollama server, e.g. https://ollama.example.com
OLLAMA_MODEL      Model name, e.g. llama3.1:70b
"""

import os

import requests

from .base import BaseProvider

_TIMEOUT = 120  # seconds


class OllamaProvider(BaseProvider):
    """LLM provider backed by the Ollama ``/api/chat`` endpoint."""

    def __init__(self) -> None:
        base_url = os.environ.get("OLLAMA_BASE_URL", "").strip()
        model = os.environ.get("OLLAMA_MODEL", "").strip()

        if not base_url:
            raise EnvironmentError(
                "OLLAMA_BASE_URL is not set. "
                "Export it to the URL of your Ollama server "
                "(e.g. export OLLAMA_BASE_URL=http://localhost:11434)."
            )
        if not model:
            raise EnvironmentError(
                "OLLAMA_MODEL is not set. "
                "Export the model name to use "
                "(e.g. export OLLAMA_MODEL=llama3.1:70b)."
            )

        self._base_url = base_url.rstrip("/")
        self._model = model

    # ------------------------------------------------------------------
    # BaseProvider interface
    # ------------------------------------------------------------------

    @property
    def model(self) -> str:
        return self._model

    @property
    def endpoint(self) -> str:
        return self._base_url

    def chat(self, messages: list[dict[str, str]]) -> str:
        url = f"{self._base_url}/api/chat"
        payload = {
            "model": self._model,
            "messages": messages,
            "stream": False,
        }
        response = requests.post(url, json=payload, timeout=_TIMEOUT)
        response.raise_for_status()
        data = response.json()

        # Native Ollama response: {"message": {"role": "assistant", "content": "..."}}
        try:
            return data["message"]["content"]
        except (KeyError, TypeError) as exc:
            raise RuntimeError(
                f"Unexpected Ollama response format: {data!r}"
            ) from exc
