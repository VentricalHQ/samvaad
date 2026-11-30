"""Make the audio a script will need ahead of the call, so the first customer to ask is not the one who waits (Track B).

Two jobs, both paid TTS and both counted before they run:
  warm_cache     the Q&A answers and FAQ lines of a script, into the TTS disk cache (first use is then instant)
  record_lines   every non-personalised line variant of a script as a wav next to the line library (<line>__<mood>__<n>.wav + .key), the way
                 scripts/generate_lines.py does; a wav that already exists with the right key is skipped, and text already in the disk cache costs nothing
Nothing here runs by itself; the caller passes a cap in rupees and the run refuses when the estimate is over it.
"""
import wave
from pathlib import Path

from voice_agent.lines import LineLibrary, audio_key
from voice_agent.speech.tts import localize_for_tts

RUPEES_PER_1000_CHARS = 2.0
QA_TONE = "calm"  # the tone the controller speaks a Q&A answer in


class OverCap(RuntimeError):
    pass


def rupees(chars: int) -> float:
    return round(chars / 1000 * RUPEES_PER_1000_CHARS, 2)


def _texts(line: dict) -> list[str]:
    text = line.get("text") or {}
    return [v for variants in (text.values() if isinstance(text, dict) else []) for v in variants if "{" not in v]


def warm_items(data: dict, questions: list[dict]) -> list[tuple[str, str]]:
    """(tone, text) for what a call speaks live from a script: the Q&A answers, the FAQ-section lines, and the lines the controller needs in the first
    seconds of a refusal or a repeated question. Distinct, in script order."""
    items: list[tuple[str, str]] = []
    for q in questions:
        if q.get("answer"):
            items.append((QA_TONE, q["answer"]))
    for faq in data.get("faq", []):
        items += [(faq.get("tone") or "warm", t) for t in _texts(faq)]
    for line in data.get("lines", []):
        if line["id"] in ("dnc_close", "faq_again_prefix"):
            items += [(line.get("tone") or "warm", t) for t in _texts(line)]
    return list(dict.fromkeys(items))


def cached(tts, tone: str, text: str) -> bool:
    """Is this text already in the memory or disk cache of `tts`? (Private names are never cached; these texts have none.)"""
    path = tts._disk_path(tone, localize_for_tts(text))
    return path is not None and path.exists()


def estimate(tts, items: list[tuple[str, str]]) -> dict:
    todo = [(tone, text) for tone, text in items if not cached(tts, tone, text)]
    chars = sum(len(t) for _, t in todo)
    return {"texts": len(items), "to_make": len(todo), "chars": chars, "inr": rupees(chars)}


def warm_cache(tts, items: list[tuple[str, str]], cap_inr: float) -> dict:
    """Synthesise what is not cached yet; refuses (nothing is spent) when the estimate is above `cap_inr`. {made, chars, inr, skipped, failed}."""
    est = estimate(tts, items)
    if est["inr"] > cap_inr:
        raise OverCap(f"{est['chars']} chars ≈ ₹{est['inr']} is over the cap of ₹{cap_inr}")
    made = chars = failed = 0
    for tone, text in items:
        if cached(tts, tone, text):
            continue
        try:
            tts.synth(text, tone)
        except Exception:
            failed += 1
            continue
        made, chars = made + 1, chars + len(text)
    return {"made": made, "chars": chars, "inr": rupees(chars), "skipped": len(items) - est["to_make"], "failed": failed}


def line_jobs(library: LineLibrary, assets: Path, voice_key: str) -> list[dict]:
    """The wavs a script's static lines still need: every variant without a placeholder whose wav is missing or was made from other text."""
    jobs = []
    for line_id, mood, n, tone, text in library.all_static():
        wav = assets / voice_key / f"{line_id}__{mood}__{n}.wav"
        key = wav.with_name(wav.name + ".key")
        if wav.exists() and key.exists() and key.read_text(encoding="utf-8").strip() == audio_key(tone, text):
            continue
        jobs.append({"wav": wav, "tone": tone, "text": text})
    return jobs


def estimate_lines(tts, jobs: list[dict]) -> dict:
    """What recording these jobs would cost: text already in the disk cache is free."""
    todo = [j for j in jobs if not cached(tts, j["tone"], j["text"])]
    chars = sum(len(j["text"]) for j in todo)
    return {"jobs": len(jobs), "paid": len(todo), "chars": chars, "inr": rupees(chars)}


def record_lines(tts, jobs: list[dict], cap_inr: float) -> dict:
    est = estimate_lines(tts, jobs)
    if est["inr"] > cap_inr:
        raise OverCap(f"{est['chars']} chars ≈ ₹{est['inr']} is over the cap of ₹{cap_inr}")
    written = chars = failed = 0
    for j in jobs:
        was_cached = cached(tts, j["tone"], j["text"])
        try:
            pcm, rate = tts.synth(j["text"], j["tone"])
        except Exception:
            failed += 1
            continue
        j["wav"].parent.mkdir(parents=True, exist_ok=True)
        with wave.open(str(j["wav"]), "wb") as w:
            w.setnchannels(1)
            w.setsampwidth(2)
            w.setframerate(rate)
            w.writeframes(pcm.tobytes())
        j["wav"].with_name(j["wav"].name + ".key").write_text(audio_key(j["tone"], j["text"]), encoding="utf-8")
        written += 1
        chars += 0 if was_cached else len(j["text"])
    return {"written": written, "chars": chars, "inr": rupees(chars), "failed": failed}
