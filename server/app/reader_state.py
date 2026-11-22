"""Reader state singleton (P0: in-memory, no DB)."""

from typing import Any


class ReaderState:
    def __init__(self) -> None:
        self._state: dict[str, Any] | None = None

    def set(self, state: dict[str, Any]) -> None:
        self._state = state

    def get(self) -> dict[str, Any]:
        if self._state is None:
            return {"available": False}
        return dict(self._state)


reader_state = ReaderState()
