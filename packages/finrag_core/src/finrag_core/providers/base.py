from collections.abc import Sequence
from typing import Protocol


class ChatProvider(Protocol):
    def complete(self, messages: Sequence[dict[str, str]]) -> str:
        """Return a model response for role/content messages."""
