"""Smooth joins between the utterances of one bot turn (and the chunks of one live line): the wav files carry ~120 ms of trailing and ~30 ms of leading silence, which add up with the
player's hand-over to a ~280 ms gap where a natural pause is 60-100 ms. `tidy` trims the silence at either end down to a short, natural amount. Never applied to the greeting, the
intro or the pitch (see KEEP_AS_IS)."""
import numpy as np

KEEP_AS_IS = ("greet_identity", "intro", "pitch_visit")  # Ashwin: "the greeting and the pitch are perfect, don't touch them" (pitch_visit_2 starts with pitch_visit)
LEAD_KEEP_MS = 15
TAIL_KEEP_MS = 60
FLOOR_DBFS = -45.0
HANDOVER_S = 0.12  # the player returns this long before a line ends when another follows, so the next chunk reaches the browser in time


def untouched(line_id: str | None) -> bool:
    return bool(line_id) and line_id.startswith(KEEP_AS_IS)


def tidy(pcm: np.ndarray, rate: int, *, trim_lead: bool = False, trim_tail: bool = False, lead_ms: int = LEAD_KEEP_MS, tail_ms: int = TAIL_KEEP_MS) -> np.ndarray:
    """The same audio with its leading and/or trailing silence cut down to `lead_ms` / `tail_ms` (silence = below FLOOR_DBFS). Silence-only audio is returned as it is."""
    if len(pcm) == 0 or not (trim_lead or trim_tail):
        return pcm
    x = pcm.astype(np.float64) / 32768
    loud = np.flatnonzero(np.abs(x) > 10 ** (FLOOR_DBFS / 20))
    if loud.size == 0:
        return pcm
    start, end = int(loud[0]), int(loud[-1]) + 1
    if trim_lead:
        start = max(0, start - int(rate * lead_ms / 1000))
    else:
        start = 0
    end = min(len(pcm), end + int(rate * tail_ms / 1000)) if trim_tail else len(pcm)
    return pcm[start:end]
