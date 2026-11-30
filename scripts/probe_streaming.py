"""LIVE probe for the streaming Natural-mode design (about 20 Sarvam calls, roughly Rs 1). Never run by tests.

    set -a; . path/to/.env; set +a
    python scripts/probe_streaming.py [--llm-runs 5] [--out data/probes/streaming.json]

Measures, with the speaker voice (not a clone):
  LLM    time to the first token and to the first clause (comma or sentence end), streamed versus non-streamed,
         both in JSON mode (the current responder prompt). Findings of the first run: plain-text streaming makes
         sarvam-105b "think" (reasoning_content eats max_tokens, finish_reason=length, empty content, even with
         reasoning_effort="low"); JSON mode does not, so streaming must stay in JSON mode.
  TTS    websocket connect time, configure-to-first-audio and total, versus the REST call, for the same 3 texts
  Audio  what each websocket `audio` message is: raw PCM or a container with a header, and its size
"""
import argparse
import asyncio
import base64
import inspect
import json
import statistics
import time
from pathlib import Path
from types import SimpleNamespace

from sarvamai import AsyncSarvamAI

from voice_agent.config import load_settings
from voice_agent.nlu.responder import Responder, load_fact_sheet, load_persona
from voice_agent.speech.tts import Tts

TEXTS = [
    "अच्छा जी!",
    "बढ़िया जी, लेंटर वाली छत है, तो अब meter के बारे में पूछ लेती हूँ.",
    "समझ सकती हूँ जी, EMI के options भी हैं, और visit free है, तो देखने में कोई commitment नहीं है, आप खुद देखकर decide कर सकते हैं.",
]
MOVES = [SimpleNamespace(line_id="ack_1", text="अच्छा"),
         SimpleNamespace(line_id="ask_meter", text="और आपके घर में सरकारी बिजली का meter लगा हुआ है, जो किसके नाम पर है?")]
RECORD = SimpleNamespace(
    fields={"city": "Pune", "bill_amount": 3000, "roof_type": "rcc"},
    turns=[SimpleNamespace(speaker="bot", text="आपकी छत किस तरह की है?"),
           SimpleNamespace(speaker="customer", text="lenter wali chhat hai")])
CLAUSE_END = (",", ".", "?", "!", "।")


def ms(t0: float) -> int:
    return round(1000 * (time.perf_counter() - t0))


def first_clause_end(text: str) -> bool:
    words = text.split()
    return len(words) >= 3 and text.rstrip().endswith(CLAUSE_END)


def reply_so_far(raw: str) -> str:
    """The text of the "reply" string in a partial JSON object (good enough for timing: no unescaping)."""
    start = raw.find('"reply"')
    if start < 0:
        return ""
    quote = raw.find('"', raw.find(":", start) + 1)
    return "" if quote < 0 else raw[quote + 1:].split('"')[0]


async def llm_streamed(client, messages) -> dict:
    t0 = time.perf_counter()
    call = client.chat.completions(model="sarvam-105b", messages=messages, temperature=0.45, max_tokens=300, stream=True,
                                   response_format={"type": "json_object"})
    stream = await call if inspect.isawaitable(call) else call
    first_token = first_clause = None
    text, chunks, finish = "", 0, None
    async for chunk in stream:
        choice = chunk.choices[0] if chunk.choices else None
        if choice is None:
            continue
        piece = choice.delta.content or ""
        if piece and first_token is None:
            first_token = ms(t0)
        text += piece
        chunks += piece != ""
        if first_clause is None and first_clause_end(reply_so_far(text)):
            first_clause = ms(t0)
        finish = choice.finish_reason or finish
    return {"first_token_ms": first_token, "first_clause_ms": first_clause, "total_ms": ms(t0), "chunks": chunks,
            "finish": finish, "text": text.strip()}


async def llm_nonstreamed_json(client, messages) -> dict:
    t0 = time.perf_counter()
    call = client.chat.completions(model="sarvam-105b", messages=messages, temperature=0.45, max_tokens=300,
                                   response_format={"type": "json_object"})
    resp = await call if inspect.isawaitable(call) else call
    return {"total_ms": ms(t0), "finish": resp.choices[0].finish_reason, "text": resp.choices[0].message.content}


def describe_audio(raw: bytes) -> str:
    if raw[:4] == b"RIFF":
        return "WAV container (RIFF header)"
    if raw[:3] == b"ID3" or raw[:2] in (b"\xff\xfb", b"\xff\xf3"):
        return "MP3"
    return "raw bytes (no known header)"


async def tts_ws(client, settings, text: str) -> dict:
    t_connect = time.perf_counter()
    async with client.text_to_speech_streaming.connect(model="bulbul:v4-flash", send_completion_event="true") as ws:
        connect_ms = ms(t_connect)
        t0 = time.perf_counter()
        await ws.configure(target_language_code="hi-IN", speaker=settings.tts_speaker, speech_sample_rate=24000,
                           output_audio_codec="linear16", min_buffer_size=30)  # the API rejects values under 30
        await ws.convert(text)
        await ws.flush()
        first_audio = None
        sizes, kinds, content_types, other = [], [], set(), []
        async for message in ws:
            kind = getattr(message, "type", type(message).__name__)
            if kind == "audio":
                if first_audio is None:
                    first_audio = ms(t0)
                raw = base64.b64decode(message.data.audio)
                sizes.append(len(raw))
                kinds.append(describe_audio(raw))
                content_types.add(message.data.content_type)
            else:
                other.append(kind)
                if kind == "event" or kind == "error":
                    break
            if ms(t0) > 8000:
                break
        return {"connect_ms": connect_ms, "first_audio_ms": first_audio, "total_ms": ms(t0), "audio_messages": len(sizes),
                "bytes": sum(sizes), "first_message_bytes": sizes[0] if sizes else None,
                "framing": sorted(set(kinds)), "content_types": sorted(content_types), "other_messages": other}


def tts_rest(tts: Tts, text: str) -> dict:
    t0 = time.perf_counter()
    pcm, rate = tts.synth(text, "warm")
    return {"total_ms": ms(t0), "seconds_of_audio": round(len(pcm) / rate, 2)}


def med(values):
    values = [v for v in values if v is not None]
    return round(statistics.median(values)) if values else None


async def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--llm-runs", type=int, default=5)
    ap.add_argument("--out", default="data/probes/streaming.json")
    args = ap.parse_args()
    settings = load_settings()
    client = AsyncSarvamAI(api_subscription_key=settings.sarvam_api_key)
    responder = Responder(lambda m: "", load_persona(), load_fact_sheet())
    json_messages = responder.messages(MOVES, RECORD)

    streamed, non_streamed, calls = [], [], 0
    for _ in range(args.llm_runs):
        streamed.append(await llm_streamed(client, json_messages))
        non_streamed.append(await llm_nonstreamed_json(client, json_messages))
        calls += 2
    tts = Tts(settings)
    ws_results, rest_results = [], []
    for text in TEXTS:
        ws_results.append(await tts_ws(client, settings, text))
        rest_results.append(tts_rest(tts, text))
        calls += 2

    print(f"\nLLM ({args.llm_runs} runs each, same moves and context)")
    print(f"  streamed JSON mode  : first token {med([r['first_token_ms'] for r in streamed])} ms, "
          f"first clause {med([r['first_clause_ms'] for r in streamed])} ms, total {med([r['total_ms'] for r in streamed])} ms")
    print(f"  non-streamed JSON   : total {med([r['total_ms'] for r in non_streamed])} ms (current responder path)")
    print("  sample streamed reply  :", streamed[0]["text"])
    print("  sample non-streamed    :", non_streamed[0]["text"])
    print("\nTTS (speaker voice, bulbul:v4-flash, 24 kHz)")
    print(f"  {'text':<12}{'ws connect':>12}{'ws first audio':>16}{'ws total':>10}{'REST total':>12}{'audio s':>9}")
    for text, w, r in zip(TEXTS, ws_results, rest_results):
        print(f"  {text[:10]:<12}{w['connect_ms']:>10}ms{str(w['first_audio_ms']) + 'ms':>16}{w['total_ms']:>8}ms"
              f"{r['total_ms']:>10}ms{r['seconds_of_audio']:>9}")
    print("\nWebSocket audio messages:")
    for text, w in zip(TEXTS, ws_results):
        print(f"  {text[:10]:<12} messages={w['audio_messages']} first_bytes={w['first_message_bytes']} "
              f"framing={w['framing']} content_types={w['content_types']} other={w['other_messages']}")
    print(f"\ncalls made: {calls}")

    out = Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps({"streamed": streamed, "non_streamed": non_streamed, "ws": ws_results, "rest": rest_results,
                               "calls": calls}, ensure_ascii=False, indent=1), encoding="utf-8")
    print("saved", out)


if __name__ == "__main__":
    asyncio.run(main())
