"""Samvaad Suno's safety net: one turn's audio sent to Sarvam's speech-to-text when Suno's reading is not to be trusted (confidence under the floor, or the output does not look like Hindi).

The call keeps its listener (Suno); only that turn is heard by Sarvam, and the turn says so (turn.listener = "sarvam", turn.stt_fallback). It costs Sarvam's STT rate for those seconds only.
"""
import io
import logging
import re
import wave

from voice_agent.speech.stt import STT_MODEL, load_keyterms

log = logging.getLogger(__name__)

TIMEOUT_S = 4.0
MIN_LETTERS = 4  # fewer letters than this: too little to judge the language by
DEVANAGARI = re.compile(r"[ऀ-ॿ]")


def language_looks_wrong(text: str, floor: float = 0.3) -> bool:
    """IndicConformer here is a Hindi model: a Marathi, Tamil or English answer comes out as garbage or in Latin letters. When fewer than `floor` of the WORDS have any Devanagari the answer is
    not Hindi (Hinglish keeps its function words in Devanagari: "EMI और net metering के options हैं" is 3 of 7 and fine; "mi marathi bolto ani majha bill" is 0 of 6)."""
    words = [w for w in text.split() if any(c.isalpha() for c in w)]
    if sum(1 for w in words for c in w if c.isalpha()) < MIN_LETTERS:
        return False
    return sum(1 for w in words if DEVANAGARI.search(w)) / len(words) < floor


def pcm_to_wav(pcm: bytes, rate: int = 16000) -> bytes:
    buf = io.BytesIO()
    with wave.open(buf, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(rate)
        w.writeframes(pcm)
    return buf.getvalue()


async def sarvam_turn_text(settings, pcm: bytes, language: str = "hi-IN", client=None) -> str | None:
    """The transcript of one utterance (PCM16 16 kHz) by Sarvam, or None. `language` "unknown" lets Sarvam detect the language (the wrong-language case)."""
    from sarvamai import AsyncSarvamAI

    client = client or AsyncSarvamAI(api_subscription_key=settings.sarvam_api_key)
    keyterms = load_keyterms()
    resp = await client.speech_to_text.transcribe(file=("turn.wav", pcm_to_wav(pcm), "audio/wav"), model=STT_MODEL, mode="codemix", language_code=language, **({"keyterms": keyterms} if keyterms else {}))
    text = (getattr(resp, "transcript", None) or "").strip()
    return text or None
