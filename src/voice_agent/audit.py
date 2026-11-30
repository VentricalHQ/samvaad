"""Audit the pre-generated line audio: transcribe each wav and flag the ones that look clipped or mispronounced.

Pre-generated lines are synthesised once and played on every call, so one unlucky sample (a word cut to "sol", a
swallowed ending) repeats in every call. The audit hears each file back with Sarvam STT (codemix) and checks:
  * key words that were known to go wrong (solar, SolarSquare, EMI, NOC, meter, बिल) are present;
  * the written Hindi words are mostly present, and the LAST words are (a clipped ending is the usual damage);
  * the clip is not far shorter than its text should take to say.
STT is noisy (English words come back in either script, small words change), so these checks look at stable things only.
"""
import difflib
import re
import wave
from dataclasses import dataclass, field
from pathlib import Path

from voice_agent.nlu.parsers import normalize

STT_INR_PER_MIN = 0.5      # a conservative estimate for the cost line (the bill is a little lower)
MIN_COVERAGE = 0.6         # share of the written Hindi words that must be heard
MIN_SECONDS_PER_WORD = 0.14  # clips shorter than this per word were cut off
DEVANAGARI = re.compile(r"[ऀ-ॿ]+")

# key term -> (regex on the EXPECTED text, spellings the transcript may use for it)
KEY_TERMS = {
    "solar": (re.compile(r"\bsolar\b(?!square)", re.I), ["solar", "सोलर", "सोलार"]),
    "solarsquare": (re.compile(r"solarsquare", re.I), ["solarsquare", "solar square", "सोलर स्क्वायर", "सोलार स्क्वायर", "सोलर स्क्वेयर"]),
    "emi": (re.compile(r"\bEMI\b"), ["emi", "ईएमआई", "ई एम आई", "e m i"]),
    "noc": (re.compile(r"\bNOC\b"), ["noc", "एनओसी", "एन ओ सी", "n o c"]),
    "meter": (re.compile(r"\bmeter\b", re.I), ["meter", "मीटर"]),
    "बिल": (re.compile(r"बिल(?!्)"), ["बिल", "bill"]),
}
MISHEARD_AS_SOLAR = ("16", "सोलह")  # "sol" cut short sounds like "सोलह" (sixteen)


@dataclass
class AuditResult:
    path: str
    line_id: str
    mood: str
    n: int
    expected: str
    tone: str = "warm"
    heard: str = ""
    seconds: float = 0.0
    coverage: float = 1.0
    problems: list[str] = field(default_factory=list)

    @property
    def flagged(self) -> bool:
        return bool(self.problems)


def wav_seconds(path: Path) -> float:
    with wave.open(str(path), "rb") as w:
        return w.getnframes() / w.getframerate()


def _hindi_tokens(text: str) -> list[str]:
    return [t for t in DEVANAGARI.findall(normalize(text))]


def _close(a: str, b: str) -> bool:
    return a == b or difflib.SequenceMatcher(None, a, b).ratio() >= 0.8


def _heard_any(token: str, heard: list[str]) -> bool:
    return any(_close(token, h) for h in heard)


def check(expected: str, heard: str, seconds: float) -> tuple[list[str], float]:
    """(problems, coverage) for one clip."""
    problems: list[str] = []
    heard_low = normalize(heard)
    for name, (pattern, spellings) in KEY_TERMS.items():
        if pattern.search(expected) and not any(sp in heard_low for sp in spellings):
            hint = " (heard as sixteen)" if name == "solar" and any(m in heard for m in MISHEARD_AS_SOLAR) else ""
            problems.append(f"keyword:{name}{hint}")
    want, got = _hindi_tokens(expected), _hindi_tokens(heard)
    coverage = sum(_heard_any(t, got) for t in want) / len(want) if want else 1.0
    if want and coverage < MIN_COVERAGE:
        problems.append(f"coverage:{coverage:.2f}")
    if len(want) >= 3 and not any(_close(t, h) for t in want[-2:] for h in got[-3:]):
        problems.append("ending:missing")  # the transcript does not END with the written ending: clipped
    words = len(re.findall(r"\S+", expected))
    if words >= 3 and seconds < words * MIN_SECONDS_PER_WORD:
        problems.append(f"short:{seconds:.1f}s for {words} words")
    return problems, coverage


def collect_targets(library, assets_dir: Path, voice_key: str, only: set[str] | None = None) -> list[tuple[Path, tuple]]:
    """(wav path, (line_id, mood, n, tone, text)) for every static variant whose wav exists."""
    out = []
    for row in library.all_static():
        line_id, mood, n, _tone, _text = row
        if only and line_id not in only:
            continue
        path = Path(assets_dir) / voice_key / f"{line_id}__{mood}__{n}.wav"
        if path.exists():
            out.append((path, row))
    return out


def estimate(targets: list[tuple[Path, tuple]], attempts: int = 1) -> dict:
    seconds = sum(wav_seconds(p) for p, _ in targets)
    minutes = seconds / 60
    return {"files": len(targets), "audio_minutes": round(minutes, 2), "stt_calls": len(targets),
            "inr": round(minutes * STT_INR_PER_MIN, 2), "worst_case_inr_with_regeneration": round(minutes * STT_INR_PER_MIN * (1 + attempts), 2)}


def audit_file(path: Path, row: tuple, transcribe) -> AuditResult:
    line_id, mood, n, tone, text = row
    result = AuditResult(str(path), line_id, mood, n, text, tone)
    result.seconds = wav_seconds(path)
    try:
        result.heard = transcribe(path) or ""
    except Exception as exc:  # an STT failure is reported, never a crash of the whole audit
        result.problems.append(f"stt_error:{type(exc).__name__}")
        return result
    result.problems, result.coverage = check(text, result.heard, result.seconds)
    return result


def audit(targets: list[tuple[Path, tuple]], transcribe) -> list[AuditResult]:
    return [audit_file(path, row, transcribe) for path, row in targets]


def regenerate(result: AuditResult, tts, transcribe, write_wav, attempts: int = 3, base_temperature: float = 0.7):
    """Draw new samples of a flagged line until one passes the audit (a slightly different temperature makes a different
    request, so Sarvam does not hand back the same cached audio). A passing sample replaces the bad file; otherwise the
    file is left alone. Returns (passed, the best AuditResult)."""
    best = result
    row = (result.line_id, result.mood, result.n, result.tone, result.expected)
    for attempt in range(1, attempts + 1):
        temperature = round(base_temperature + (0.02 * attempt if attempt % 2 else -0.02 * attempt), 3)
        pcm, rate = tts.synth(result.expected, result.tone, temperature=temperature)
        candidate_path = Path(result.path).with_suffix(".candidate.wav")
        write_wav(candidate_path, pcm, rate)
        try:
            candidate = audit_file(candidate_path, row, transcribe)
            if not candidate.flagged:
                candidate_path.replace(result.path)
                candidate.path = result.path
                return True, candidate
            if len(candidate.problems) < len(best.problems):
                best = candidate
        finally:
            candidate_path.unlink(missing_ok=True)
    return False, best
