"""Hear the pre-generated lines back and flag the ones that look clipped or mispronounced.

    python scripts/audit_lines.py                      # ESTIMATE only: files, minutes of audio, rupees. No API calls.
    python scripts/audit_lines.py --run                # transcribe every wav and report the flagged ones
    python scripts/audit_lines.py --run --regenerate   # also draw new samples for the flagged lines (a passing one replaces the file)
    python scripts/audit_lines.py --run --only ask_open,intro

Works inside the pod: the wavs are read from ASSETS_DIR/<voice_key>/ and the key comes from the environment.
Costs money only with --run (about Rs 0.5 per minute of audio; regeneration adds a TTS call and another check per attempt).
"""
import argparse
import dataclasses
import json
import time
import wave
from pathlib import Path

from sarvamai import SarvamAI

from voice_agent import audit
from voice_agent.config import load_settings
from voice_agent.lines import LineLibrary, assets_dir, content_path
from voice_agent.speech.tts import Tts


def write_wav(path: Path, pcm, rate: int) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with wave.open(str(path), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(rate)
        w.writeframes(pcm.tobytes())


def main(argv=None, client=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--voice", choices=["speaker", "clone"], default="speaker")
    ap.add_argument("--only", help="comma-separated line ids (faq lines are faq_<id>)")
    ap.add_argument("--run", action="store_true", help="actually call Sarvam (costs money)")
    ap.add_argument("--regenerate", action="store_true", help="redraw flagged lines (needs --run)")
    ap.add_argument("--attempts", type=int, default=3)
    ap.add_argument("--report", default=None, help="where to write the JSON report")
    args = ap.parse_args(argv)
    if args.regenerate and not args.run:
        raise SystemExit("--regenerate needs --run")

    settings = load_settings()
    if args.voice == "speaker":
        settings = dataclasses.replace(settings, voice_id=None)
    elif not settings.voice_id:
        raise SystemExit("VOICE_ID is not set")
    tts = Tts(settings)  # no disk cache: audit and regeneration look at fresh samples
    root = assets_dir()
    lib = LineLibrary.load(content_path(), tts.voice_key, root, agent_name=settings.agent_name)
    only = set(args.only.split(",")) if args.only else None
    targets = audit.collect_targets(lib, root, tts.voice_key, only)
    est = audit.estimate(targets, args.attempts if args.regenerate else 0)
    print(f"{est['files']} wav files, {est['audio_minutes']} min of audio, {est['stt_calls']} STT calls, about Rs {est['inr']}"
          + (f" (up to Rs {est['worst_case_inr_with_regeneration']} with regeneration)" if args.regenerate else ""))
    if not args.run:
        print("estimate only; pass --run to transcribe them")
        return est

    client = client or SarvamAI(api_subscription_key=settings.sarvam_api_key)

    def transcribe(path: Path) -> str:
        r = client.speech_to_text.transcribe(file=(path.name, path.read_bytes(), "audio/wav"), model="saaras:v4",
                                             mode="codemix", language_code="hi-IN")
        return r.transcript

    results = audit.audit(targets, transcribe)
    flagged = [r for r in results if r.flagged]
    for r in flagged:
        print(f"FLAG {r.line_id}/{r.mood}/{r.n}: {', '.join(r.problems)} | want: {r.expected[:60]} | heard: {r.heard[:60]}")
    print(f"{len(flagged)} of {len(results)} files flagged")
    fixed = []
    if args.regenerate:
        for r in flagged:
            ok, best = audit.regenerate(r, tts, transcribe, write_wav, attempts=args.attempts)
            print(("FIXED " if ok else "STILL BAD ") + f"{r.line_id}/{r.mood}/{r.n}")
            if ok:
                fixed.append(f"{r.line_id}__{r.mood}__{r.n}")
    report = Path(args.report or f"data/probes/audit-{time.strftime('%Y%m%d-%H%M%S')}.json")
    report.parent.mkdir(parents=True, exist_ok=True)
    report.write_text(json.dumps({"estimate": est, "flagged": [dataclasses.asdict(r) for r in flagged], "fixed": fixed},
                                 ensure_ascii=False, indent=1), encoding="utf-8")
    print("report:", report)
    return {"flagged": flagged, "fixed": fixed}


if __name__ == "__main__":
    main()
