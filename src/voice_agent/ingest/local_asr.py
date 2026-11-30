"""Local speech-to-text for two-channel call recordings: split the channels, transcribe each with mlx-whisper, drop what Whisper invents over silence,
find the agent's channel and merge the two into time-ordered turns. Free and offline apart from the one-time model download."""
import re

import numpy as np

MODEL = "mlx-community/whisper-large-v3-turbo"
RATE = 16000
MIN_RMS = 0.004           # a segment over audio quieter than this is a hallucination, not speech
MAX_COMPRESSION = 2.4     # Whisper's own repetition-loop signal
AGENT_WORDS = re.compile(r"नमस्ते|नमस्कार|सोलर|स्क्वायर|solar|square|बोल रह|कंपनी|कॉल कर|बात कर रह|मैं .{0,20} से|आपने इन्क्वायरी|enquiry|inquiry|इन्क्वायरी", re.I)


def load_audio(path):
    """(samples, rate) of a recording; samples are float32, shape (n,) or (n, channels). Needs no ffmpeg (libsndfile reads mp3)."""
    import soundfile as sf

    data, rate = sf.read(str(path), dtype="float32", always_2d=False)
    return data, rate


def split_channels(samples, rate: int) -> list:
    """One 16 kHz float32 array per channel."""
    from scipy.signal import resample_poly

    x = samples if samples.ndim == 2 else samples[:, None]
    out = []
    for ch in range(x.shape[1]):
        a = x[:, ch]
        out.append(np.ascontiguousarray(resample_poly(a, RATE, rate) if rate != RATE else a, dtype="float32"))
    return out


def transcribe_channel(audio, model: str = MODEL, language: str = "hi") -> list[dict]:
    """Segments [{start, end, text, ...whisper scores}] of one channel."""
    import mlx_whisper

    # Settings chosen by comparing three decodings of the same calls: no carry-over of text between windows (it fed repetition loops), stricter limits on
    # silence, low confidence and repetition, and a temperature fallback. Silence skipping (transcribe_speech) was worse: loops and merged turns.
    result = mlx_whisper.transcribe(audio, path_or_hf_repo=model, language=language, condition_on_previous_text=False, no_speech_threshold=0.5,
                                    logprob_threshold=-0.8, compression_ratio_threshold=2.0, temperature=(0.0, 0.2, 0.4), verbose=None)
    return list(result.get("segments") or [])


FRAME_S = 0.03
GAP_S = 0.4              # silence kept between regions in the compact audio
MERGE_S = 1.0            # regions closer than this are one
PAD_S = 0.25
VOICE_RMS = 0.008        # a frame louder than this is voice (channels are quiet, so this is low)


def speech_regions(audio) -> list[tuple[float, float]]:
    """[(start_s, end_s)] of the voiced parts of one channel: loud frames, short gaps bridged, a little padding."""
    n = int(FRAME_S * RATE)
    frames = len(audio) // n
    if frames == 0:
        return []
    rms = np.sqrt(np.mean(np.square(audio[: frames * n].reshape(frames, n)), axis=1))
    voiced = np.flatnonzero(rms > VOICE_RMS)
    if len(voiced) == 0:
        return []
    regions: list[list[float]] = []
    for f in voiced:
        t0, t1 = f * FRAME_S, (f + 1) * FRAME_S
        if regions and t0 - regions[-1][1] < MERGE_S:
            regions[-1][1] = t1
        else:
            regions.append([t0, t1])
    total = len(audio) / RATE
    out = [(max(0.0, a - PAD_S), min(total, b + PAD_S)) for a, b in regions if b - a >= 0.15]
    merged: list[list[float]] = []
    for a, b in out:
        if merged and a <= merged[-1][1]:
            merged[-1][1] = max(merged[-1][1], b)
        else:
            merged.append([a, b])
    return [(a, b) for a, b in merged]


def compact(audio, regions):
    """(the regions joined with short silences, a function mapping a time in that audio back to the original recording)."""
    gap = np.zeros(int(GAP_S * RATE), dtype="float32")
    pieces, starts, t = [], [], 0.0
    for a, b in regions:
        piece = audio[int(a * RATE): int(b * RATE)]
        starts.append(t)
        pieces.append(piece)
        pieces.append(gap)
        t += len(piece) / RATE + GAP_S

    def to_original(x: float) -> float:
        for k in range(len(regions) - 1, -1, -1):
            if x >= starts[k]:
                a, b = regions[k]
                return min(a + (x - starts[k]), b)
        return regions[0][0]
    return (np.concatenate(pieces) if pieces else audio[:0]), to_original


def transcribe_speech(audio, model: str = MODEL, language: str = "hi") -> list[dict]:
    """Segments of one channel with the silence skipped (the model sees only the voiced parts); times are in the original recording."""
    regions = speech_regions(audio)
    if not regions:
        return []
    short, to_original = compact(audio, regions)
    segs = transcribe_channel(short, model, language)
    return [{**s, "start": to_original(s["start"]), "end": max(to_original(s["end"]), to_original(s["start"]))} for s in segs]


def clean_segments(segments: list[dict], audio) -> list[dict]:
    """Drop empty segments, probable non-speech, repetition loops, and anything over (near) silence in this channel."""
    kept = []
    for s in segments:
        text = (s.get("text") or "").strip()
        if not text:
            continue
        if s.get("no_speech_prob", 0) > 0.6 and s.get("avg_logprob", 0) < -1.0:
            continue
        if s.get("compression_ratio", 0) > MAX_COMPRESSION:
            continue
        a, b = int(s["start"] * RATE), max(int(s["end"] * RATE), int(s["start"] * RATE) + 1)
        chunk = audio[a:b]
        if len(chunk) == 0 or float(np.sqrt(np.mean(np.square(chunk)))) < MIN_RMS:
            continue
        kept.append({**s, "text": text})
    return kept


def agent_channel(channels: list[list[dict]]) -> int:
    """Which channel is the agent: the one whose first lines sound like the caller introducing the company; else the one that speaks first."""
    score = [sum(bool(AGENT_WORDS.search(s["text"])) for s in segs[:4]) for segs in channels]
    if max(score) > min(score):
        return score.index(max(score))
    first = [segs[0]["start"] if segs else float("inf") for segs in channels]
    return first.index(min(first))


def merge(channels: list[list[dict]], agent_idx: int, max_gap_s: float = 2.0) -> list[dict]:
    """Time-ordered turns [{role, start_s, end_s, text}]; one speaker's neighbouring segments (less than max_gap_s apart) are one turn."""
    tagged = [("agent" if i == agent_idx else "customer", s) for i, segs in enumerate(channels) for s in segs]
    turns: list[dict] = []
    for role, s in sorted(tagged, key=lambda rs: (rs[1]["start"], rs[1]["end"])):
        if turns and turns[-1]["role"] == role and s["start"] - turns[-1]["end_s"] < max_gap_s:
            turns[-1]["text"] += " " + s["text"]
            turns[-1]["end_s"] = max(turns[-1]["end_s"], s["end"])
        else:
            turns.append({"role": role, "start_s": s["start"], "end_s": s["end"], "text": s["text"]})
    return turns


def transcribe_call(path, model: str = MODEL, language: str = "hi", vad: bool = False) -> list[dict]:
    """A two-channel recording as merged turns [{role, start_s, end_s, text}] (the agent's channel found automatically)."""
    samples, rate = load_audio(path)
    channels = split_channels(samples, rate)
    segs = [clean_segments(transcribe_speech(c, model, language) if vad else transcribe_channel(c, model, language), c) for c in channels]
    if len(channels) == 1:
        return merge(segs, 0)
    return merge(segs, agent_channel(segs))
