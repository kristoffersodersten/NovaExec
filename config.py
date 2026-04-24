from dataclasses import dataclass
from typing import Union


@dataclass
class OllamaConfig:
    provider: str = "ollama"
    base_url: str = "http://localhost:11434"
    model: str = "llama3"


@dataclass
class DeepSeekConfig:
    provider: str = "deepseek"
    api_key: str = ""
    model: str = "deepseek-chat"
    base_url: str = "https://api.deepseek.com/v1"


ProviderConfig = Union[OllamaConfig, DeepSeekConfig]
