import requests

from config import OllamaConfig


def chat(config: OllamaConfig, messages: list) -> str:
    """Send a chat request to Ollama and return the assistant's reply."""
    url = f"{config.base_url.rstrip('/')}/api/chat"
    payload = {
        "model": config.model,
        "messages": messages,
        "stream": False,
    }
    resp = requests.post(url, json=payload, timeout=120)
    resp.raise_for_status()
    return resp.json()["message"]["content"]
