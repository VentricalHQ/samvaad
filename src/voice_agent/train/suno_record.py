"""Samvaad Suno (the listener) as a registry component, family "suno". The model is Whisper large-v3-turbo as it comes (untuned) and it runs on the host (scripts/suno_server.py), so the
record only describes it. suno 0.1.0 is experimental until it has been measured against Sarvam's STT on real calls.

    python -m voice_agent.train.suno_record register     # only the pod may, on the shared registry
"""
import argparse
from datetime import datetime, timezone
from pathlib import Path

from voice_agent.train import registry

FAMILY = "suno"
SUNO_0_2_0 = {
    "version": "0.2.0", "status": "experimental",
    "base_model": "ai4bharat/indicconformer_stt_hi_hybrid_ctc_rnnt_large (CTC head, ONNX export OpenVoiceOS/ai4bharat-indicconformer-hi-onnx, run with onnx-asr)", "tuning": "none (the model as published) + Samvaad's own pieces around it",
    "runtime": "onnxruntime on the Mac host CPU (scripts/suno_server.py, ws://127.0.0.1:8095; --engine whisper gives 0.1.0 for comparison)",
    "audio": {"encoding": "linear16", "rate": "16000 (8000 is upsampled by the server)", "language": "hi", "endpointing": "energy VAD with an adaptive noise floor; 500 ms of silence ends an utterance (configurable per call); partials every 300 ms by re-decoding the growing buffer"},
    "decode": {"head": "CTC", "confidence": "per final: {mean, min, tokens} from the CTC token probabilities", "text_clean_up": "scripts/suno_text.py: leading अः dropped, English digit words and long Hindi digit runs to digits, Hinglish loanwords the parsers do not read (landlord, next month, noc, rcc, emi, kw)"},
    "licence": {"model": "MIT per the Hugging Face metadata of ai4bharat/indic-conformer-600m-multilingual and indicconformer_stt_hi_hybrid_ctc_rnnt_large; the ONNX export used here declares MIT", "code": "AI4Bharat/IndicConformerASR MIT (Copyright (c) 2024 AI4Bhārat); onnx-asr MIT (Copyright (c) 2025 Ilya Stupakov)",
                "check_needed": "the official AI4Bharat repos are gated on Hugging Face: a human must read the actual model card and LICENSE once with a logged-in account", "notice": "THIRD_PARTY_NOTICES.md"},
    "known_limits": ["real telephony audio (µ-law/codec artefacts, echo): only browser audio and a resampled 8 kHz simulation were tested (TECH-47)", "capacity and availability: one replica, one decode at a time (EKS stage)",
                     "no speaker separation (overlap, diarisation)", "Hindi only: other languages go to Sarvam per turn when SUNO_SARVAM_FALLBACK=on (the language check is by script, not a language ID)",
                     "CTC head only: the RNNT head of the hybrid model needs the gated weights and a NeMo export (a human with a logged-in Hugging Face account)", "confidence floor 0.6 is a first value until the calibration on listened turns (scripts/suno_calibrate.py)",
                     "partials of a turn longer than 8 s decode only its last 8 s", "names and addresses are not normalised beyond digits, loanwords and city/DISCOM near-misses"],
    "evaluation": {"vs_sarvam": None, "latency": None, "note": "platform-de's offline evaluation on 277 turns (CER vs Sarvam, entity agreement, latency); the Whisper-turbo column is suno 0.1.0"},
    "summary": "Samvaad Suno on IndicConformer (Hindi hybrid CTC head) with our own endpointing, partials, text clean-up and a confidence per final: local, free, ~0.1 s per utterance, customer audio never leaves the laptop",
}
SUNO_0_1_0 = {
    "version": "0.1.0", "status": "experimental",
    "base_model": "mlx-community/whisper-large-v3-turbo", "tuning": "none (untuned Whisper large-v3-turbo)", "runtime": "mlx-whisper on the Mac host (scripts/suno_server.py, ws://127.0.0.1:8095)",
    "audio": {"encoding": "linear16", "rate": 16000, "language": "hi", "endpointing": "energy VAD with an adaptive noise floor; 500 ms of silence ends an utterance (the same as Sarvam's STT)"},
    "decode": {"temperature": 0.0, "condition_on_previous_text": False, "no_speech_drop": 0.6, "initial_prompt": "the business key terms (data/keyterms)"},
    "evaluation": {"vs_sarvam": None, "latency": None, "note": "measured by platform-de offline (WER vs Sarvam) and by Track B live (end of speech to final transcript)"},
    "summary": "the first Samvaad listener: untuned Whisper large-v3-turbo, local, free, customer audio never leaves the laptop",
}


def record_of(h: dict = SUNO_0_1_0) -> dict:
    now = datetime.now(timezone.utc).isoformat(timespec="seconds")
    return {"family": FAMILY, "version": h["version"], "kind": "release", "created_at": now, "aliases": [], "base_model": h["base_model"], "tuning": h["tuning"], "runtime": h["runtime"],
            "audio": h["audio"], "decode": h["decode"], "evaluation": h["evaluation"], "latency": {}, **({"licence": h["licence"]} if h.get("licence") else {}), "lifecycle": {"status": h["status"], "note": "registered before any evaluation", "since": now},
            "changelog": {"summary": h["summary"], "metrics": {}, "parent": None}, "files": {}}


def register_all(directory: Path, conn=None) -> list[str]:
    registry.require_pod(conn, "register suno releases")
    existing, _ = registry.runs(directory, conn, FAMILY)
    done = []
    for h in (SUNO_0_1_0, SUNO_0_2_0):
        if h["version"] not in existing:  # (never overwrites)
            registry.register(record_of(h), directory, conn)
            done.append(h["version"])
    return done


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="voice_agent.train.suno_record")
    ap.add_argument("cmd", choices=["register"])
    ap.add_argument("--dir", type=Path)
    args = ap.parse_args(argv)
    conn = registry.get_conn()
    try:
        print("registered:", register_all(args.dir or registry.models_dir(), conn))
    finally:
        if conn is not None:
            conn.close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
