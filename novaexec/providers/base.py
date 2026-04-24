"""Abstract base class for LLM providers."""

from abc import ABC, abstractmethod


class BaseProvider(ABC):
    """Common interface every provider must implement."""

    @property
    @abstractmethod
    def model(self) -> str:
        """Human-readable model identifier (printed in the UI header)."""

    @property
    @abstractmethod
    def endpoint(self) -> str:
        """Base URL / endpoint string (printed in the UI header)."""

    @abstractmethod
    def chat(self, messages: list[dict[str, str]]) -> str:
        """Send *messages* to the provider and return the assistant reply text.

        Raises:
            requests.HTTPError: on non-2xx responses.
            requests.Timeout: if the server does not respond in time.
            RuntimeError: for provider-specific failures.
        """
