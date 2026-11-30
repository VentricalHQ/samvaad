"""What the session needs from audio I/O. Device-backed or WebSocket-backed classes implement these."""
from collections.abc import AsyncIterator, Callable
from typing import Protocol

import numpy as np


class MicStream(Protocol):
    def chunks(self) -> AsyncIterator[bytes]:
        """16 kHz int16 mono chunks of exactly 3,200 bytes (100 ms)."""

    def close(self) -> None: ...


class Player(Protocol):
    is_playing: bool
    on_chunk: Callable[[np.ndarray], None] | None  # called with each 16 kHz chunk actually played

    async def play(self, pcm: np.ndarray, rate: int) -> float:
        """Play int16 mono audio; return the fraction played (1.0 if completed)."""

    def stop(self) -> None:
        """Make the current play() return early."""
