# Streaming Natural mode: design draft (not implemented)

Status: research only, from the installed `sarvamai` 0.1.49 sources. No live calls were made, so every
latency figure below is an estimate until the probe in section 7 is run (needs approval; about 20 calls, ₹1).

## 0. PROBE RESULTS (live, 21 calls, about Rs 1; speaker voice; scripts/probe_streaming.py)

| | measured |
|---|---|
| LLM, JSON mode, streamed: first content | 184 ms (one run); whole reply 252 ms |
| LLM, JSON mode, non-streamed (5 runs) | 245-375 ms total (median 326 ms) |
| LLM, plain text (no JSON mode), streamed | BROKEN: the model "thinks"; 1,087 chars of `reasoning_content`, empty content, `finish_reason=length` at max_tokens=300, even with `reasoning_effort="low"` |
| TTS REST, bulbul:v4-flash, 24 kHz | 625 ms (0.6 s of audio), 1,067 ms (3.8 s), 2,185 ms (8.5 s): grows with length |
| TTS websocket: connect | 48-241 ms (3 runs) |
| TTS websocket: configure+convert+flush to first audio (medium text) | 250 ms; total 846 ms for 3.8 s of audio; 6 audio messages |
| WebSocket audio framing | RAW PCM: `content_type="audio/pcm"`, no header; first message 39,360 bytes (0.82 s), then 34,560 (0.72 s) each, a final `event` message |
| WebSocket config | `min_buffer_size` must be >= 30 (422 otherwise) |

Conclusions: (1) the biggest win is the TTS websocket (about 250 ms to first audio versus about 1,000 ms for REST), not LLM
streaming, because the LLM already answers a short reply in about 250-330 ms. (2) Streaming must stay in JSON mode; the plain-text
idea in section 3 (decision 2) is wrong. (3) Audio is raw linear16, so no decoding is needed.
**Revised recommendation:** phase 1 = TTS websocket only, with the whole-reply LLM call and the existing full-reply guardrail kept
(no hybrid needed); expected first audio about 0.3 s (LLM) + 0.25 s (TTS) = about 0.6 s plus the interpreter on turns that need it.
Phase 2 (optional): stream the LLM in JSON mode for about 100 ms more, which needs an incremental parser and per-chunk guarding.

## 1. Goal and today's pipeline

Goal: first audio about 0.8 s after the customer stops speaking in Natural mode.

Today, per generated turn: STT final -> controller (parsers: instant; interpreter when needed: median about 250-300 ms)
-> responder LLM, the whole JSON reply (about 0.4-1.0 s) -> Sarvam TTS REST for the first chunk (measured 910 ms for 1.8 s
of audio) -> playback. Observed: generated turns take 1.0-1.6 s, script turns 0.1-0.6 s.

## 2. What the SDK offers (sarvamai 0.1.49)

- LLM: `AsyncSarvamAI(...).chat.completions(..., stream=True)` returns an `AsyncIterator[ChatCompletionChunk]`.
  `chunk.choices[0].delta.content` is the text increment; `finish_reason` arrives on the last chunk;
  `delta.reasoning_content` exists (reasoning tokens were 0 in every probe so far).
- TTS WebSocket: `async with client.text_to_speech_streaming.connect(model="bulbul:v4-flash",
  send_completion_event="true") as ws`, then
  - `await ws.configure(target_language_code="hi-IN", speaker="ritu_hi_customer_warm", pace=, pitch=, temperature=,
    speech_sample_rate=24000, output_audio_codec="linear16", min_buffer_size=, max_chunk_length=)`. For v4-flash the speaker
    must be a persona id (our default already is). `configure` can be re-sent at any time and flushes the buffer.
  - `await ws.convert(text)` (1-2500 chars, under 500 recommended); text is buffered until `min_buffer_size` characters
    (default 50) or `await ws.flush()`; `await ws.ping()`; the connection closes after one minute idle.
  - Inbound: audio messages (`data.audio` base64, `data.content_type`), an optional completion event
    (`send_completion_event`), and errors.
- Cloned voice: a separate socket, `client.voice_cloning_streaming` (configure with `VoiceCloningConfigureConnection`,
  `voice_id=` or `ref_audio=`, then convert/flush). Beta. It auto-detects the language from the first text unless
  `target_language_code` is given; detection is unreliable on short code-mixed text, so pass `hi-IN` explicitly.
- The REST `voice_cloning.convert_stream` yields bytes too, but is a plain HTTP stream.

## 3. Proposed pipeline

```
interpreter/parsers -> controller moves
  -> LLM stream (plain text, ~60 tokens max) -> chunker (clause/sentence) -> per-chunk guard
  -> TTS websocket convert()+flush() -> PCM chunks -> hub.play_stream()
  -> [scripted, pre-generated question wav, played right after]
```

Key decisions:

1. **Hybrid reply (phase 1): the LLM writes only the lead-in** (a reaction and at most one reason, 8-14 words); the controller's
   scripted question follows as a pre-generated wav. Benefits: the first audio depends on about 10 tokens, not a whole reply;
   the question stays approved verbatim, so the end-of-reply "must end with the question" check disappears; and a guard
   failure at any point simply degrades to "script question only". Cost: no merged or reworded questions. Phase 2 can stream the
   whole reply and append the scripted question audio when the model's last chunk lacks a question.
2. **Plain-text output instead of JSON** for streaming. Streaming `{"reply": "..."}` needs an incremental JSON string
   extractor, and the JSON schema is what the model hijacked twice. Plain text with "output only the words you speak" removes
   that failure class. Trade-off: no `response_format=json_object` safety net, so strip stray prefixes ("Here is...") and rely on the guard.
3. **Guard per chunk, before it reaches TTS**: banned words, digits not said by the customer, romanised Hindi, human/AI claims,
   markup. Length is enforced by `max_tokens` and by cutting the stream after the second sentence. A failing chunk cancels the
   stream and drops the rest; what was already spoken stays (it passed the guard).
4. **Audio plumbing:** the hub's `Player.play(pcm, rate)` takes a whole array. Add `play_stream(chunks: AsyncIterator[ndarray], rate)`:
   send chunks as they arrive with the existing 200 ms lead pacing, tolerate underruns, same `stop()` and `on_chunk` behaviour. The
   browser side needs no change (it already queues PCM after a `format` message). The scripted question wav starts the moment the
   stream ends, prefetched so there is no gap.
5. **TTS socket lifecycle:** one connection per call, opened at call start in parallel with the greet; a ping about every 30 s
   (idle close is 60 s); reconnect once on drop; `configure` only when the tone changes (it flushes). Barge-in: cancel the LLM
   stream (`aclose`), discard queued chunks, and either re-`configure` or reconnect to drop buffered text.
6. **Keep the existing 1.8 s hard cap**, now measured to the first audio chunk. On a miss, play the scripted utterances as today.
7. **Feature flag** `STREAMING=on|off` (default off), Natural mode only; Script mode is untouched. If the cloned voice is set, use the
   cloning socket, falling back to the REST path on error.

## 4. Latency estimate (unverified)

interpreter 0-300 ms (parser-handled turns: 0) + LLM time to first clause 300-500 ms + TTS first chunk 300-600 ms
= about 0.8-1.4 s. 0.8 s is realistic only for parser-handled turns with a short first clause. A lead-in plus a pre-generated
question also hides the rest of the reply's latency behind the lead-in's playback.

## 5. Risks

1. **Latency numbers are guesses.** Time to first token of sarvam-105b and the TTS websocket's first-audio time are unmeasured; if
   the websocket is not meaningfully faster than REST (910 ms), the gain is small. Measure first (section 7).
2. **Audio framing is undocumented in the SDK:** it is not stated whether each `audio` message is raw PCM or a self-contained
   container (wav/mp3 header). Must be checked live; wrong handling gives clicks. `linear16` is the intended choice.
3. **Streaming + guard trade-off:** speech starts before the full text is known. Mitigated by per-chunk checks and the hybrid design, but
   not by a whole-reply check; phase 1 deliberately avoids needing one.
4. **Prosody across chunks:** TTS per clause can sound choppy or change pitch between chunks; `min_buffer_size` and chunk boundaries
   need tuning by ear. The scripted question wav is a different synthesis session, so a small tone mismatch at the seam is likely.
5. **Websocket fragility:** idle closes, mid-call drops, ordering of audio after `configure`, behaviour after a barge-in. Needs a
   reconnect path and a fallback to the REST synth.
6. **Cloned-voice streaming is beta**, with language auto-detection pitfalls.
7. **Cost:** TTS streaming and LLM streaming prices are not stated in the SDK; assumed equal to REST per character and per token.
8. **Testing:** everything must be testable with fakes (async LLM stream, fake TTS socket, fake player); the live behaviour only shows in calls.

## 6. Phases

- P0: live probe, about 20 calls (see below). Half an hour.
- P1: hybrid streaming (lead-in + scripted question), flag off by default, full fake-based tests. About 4-5 hours.
- P2: whole-reply streaming with scripted-question append, only if P1 shows the merge/reword is worth it.

## 7. Live probe (needs approval)

A standalone script (not part of the app): (a) 10 streamed LLM calls with the real responder prompt, logging time to first token, to the first
comma/sentence end, and total; (b) 10 TTS websocket sessions, logging connect time, configure-to-first-audio, and the audio message
framing (is `audio` raw PCM or a wav?), compared with the REST first-chunk time for the same text. About ₹1. Output: a table and a go/no-go
for P1.

## 8. Open questions for Ashwin

- The new call flow he is still deciding: hybrid (lead-in + scripted question) or full-reply streaming?
- Is a slightly choppier seam between generated lead-in and the scripted question acceptable?
