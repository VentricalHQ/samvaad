"""Pre-generate line audio:  python scripts/generate_lines.py [--voice speaker|clone] (--only id,id | --all) [--force]

Writes $ASSETS_DIR (default assets/lines)/<voice_key>/<line_id>__<mood>__<n>.wav (git-ignored). Existing files are skipped
unless --force. Prints characters sent and a rough rupee estimate.
"""
import argparse
import dataclasses
import wave

from voice_agent.config import load_settings
from voice_agent.lines import LineLibrary, assets_dir, audio_key, content_path
from voice_agent.speech.tts import Tts

RUPEES_PER_1000_CHARS = 2.0


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--voice", choices=["speaker", "clone"], default="speaker")
    ap.add_argument("--only", help="comma-separated line ids (faq lines are faq_<id>)")
    ap.add_argument("--all", action="store_true", help="generate every line (costs money; prefer --only)")
    ap.add_argument("--force", action="store_true")
    args = ap.parse_args()
    if not args.only and not args.all:
        raise SystemExit("pass --only <id,id,...> (or --all to generate every line deliberately)")

    settings = load_settings()
    if args.voice == "speaker":
        settings = dataclasses.replace(settings, voice_id=None)
    elif not settings.voice_id:
        raise SystemExit("VOICE_ID is not set in .env (run scripts/clone_voice.py first)")
    tts = Tts(settings)
    assets = assets_dir()  # ASSETS_DIR in the cluster; created below if missing
    lib = LineLibrary.load(content_path(), tts.voice_key, assets, agent_name=settings.agent_name)
    only = set(args.only.split(",")) if args.only else None

    chars = done = skipped = 0
    for line_id, mood, n, tone, text in lib.all_static():
        if only and line_id not in only:
            continue
        out = assets / tts.voice_key / f"{line_id}__{mood}__{n}.wav"
        if out.exists() and not args.force:
            skipped += 1
            continue
        pcm, rate = tts.synth(text, tone)
        out.parent.mkdir(parents=True, exist_ok=True)
        with wave.open(str(out), "wb") as w:
            w.setnchannels(1)
            w.setsampwidth(2)
            w.setframerate(rate)
            w.writeframes(pcm.tobytes())
        out.with_name(out.name + ".key").write_text(audio_key(tone, text), encoding="utf-8")  # so an edited line never plays this wav
        chars += len(text)
        done += 1
        print(f"{out.name}  {len(pcm) / rate:.1f}s")
    print(f"generated {done}, skipped {skipped}; {chars} chars ≈ ₹{chars / 1000 * RUPEES_PER_1000_CHARS:.2f}")


if __name__ == "__main__":
    main()
