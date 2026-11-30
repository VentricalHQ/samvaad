import wave
from pathlib import Path

import numpy as np


class Recorder:
    """Stereo call recording: left = customer, right = bot.

    Customer chunks set the clock: every add_customer() writes that many frames and drains the same
    number of queued bot samples (zero-padded if the bot is quiet), so both channels stay aligned.
    """

    def __init__(self, path: Path, rate: int = 16000):
        Path(path).parent.mkdir(parents=True, exist_ok=True)
        self._wav = wave.open(str(path), "wb")
        self._wav.setnchannels(2)
        self._wav.setsampwidth(2)
        self._wav.setframerate(rate)
        self._bot = np.zeros(0, dtype=np.int16)
        self._closed = False

    def add_bot(self, pcm: np.ndarray) -> None:
        if not self._closed:
            self._bot = np.concatenate([self._bot, pcm.astype(np.int16, copy=False)])

    def add_customer(self, chunk: bytes) -> None:
        if self._closed:
            return
        left = np.frombuffer(chunk, dtype=np.int16)
        n = len(left)
        right = self._bot[:n]
        self._bot = self._bot[n:]
        if len(right) < n:
            right = np.pad(right, (0, n - len(right)))
        self._write(left, right)

    def _write(self, left: np.ndarray, right: np.ndarray) -> None:
        self._wav.writeframes(np.column_stack([left, right]).astype(np.int16).tobytes())

    def close(self) -> None:
        if self._closed:
            return
        if len(self._bot):  # bot audio that outlasted the customer stream
            self._write(np.zeros(len(self._bot), dtype=np.int16), self._bot)
            self._bot = self._bot[:0]
        self._closed = True
        self._wav.close()
