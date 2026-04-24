"""
DeepSeek provider for NovaExec.

Uses the DeepSeek OpenAI-compatible ``/v1/chat/completions`` endpoint.

Required environment variables
--------------------------------
DEEPSEEK_API_KEY  Your DeepSeek API key
DEEPSEEK_MODEL    Model name, e.g. deepseek-chat  (default: deepseek-chat)
"""

import os

import requests

from .base import BaseProvider

_API_BASE = "https://api.deepseek.com"
_TIMEOUT = 120  # seconds


class DeepSeekProvider(BaseProvider):
    """LLM provider backed by the DeepSeek ``/v1/chat/completions`` endpoint."""

    def __init__(self) -> None:
        api_key = os.environ.get("DEEPSEEK_API_KEY", "").strip()
        model = os.environ.get("DEEPSEEK_MODEL", "deepseek-chat").strip()

        if not api_key:
            raise EnvironmentError(
                "DEEPSEEK_API_KEY is not set. "
                "Export your DeepSeek API key "
                "(e.g. export DEEPSEEK_API_KEY=sk-...)."
            )

        self._api_key = api_key
        self._model = model

    # ------------------------------------------------------------------
    # BaseProvider interface
    # ------------------------------------------------------------------

    @property
    def model(self) -> str:
        return self._model

    @property
    def endpoint(self) -> str:
        return _API_BASE

    def chat(self, messages: list[dict[str, str]]) -> str:
        url = f"{_API_BASE}/v1/chat/completions"
        headers = {
            "Authorization": f"Bearer {self._api_key}",
            "Content-Type": "application/json",
        }
        payload = {
            "model": self._model,
            "messages": messages,
            "stream": False,
        }
        response = requests.post(
            url, headers=headers, json=payload, timeout=_TIMEOUT
        )
        response.raise_for_status()
        data = response.json()

        # OpenAI-compatible response: {"choices": [{"message": {"content": "..."}}]}
        try:
            return data["choices"][0]["message"]["content"]
        except (KeyError, IndexError, TypeError) as exc:
            raise RuntimeError(
                f"Unexpected DeepSeek response format: {data!r}"
            ) from exc
