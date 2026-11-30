# Lead Qualification Voice Agent MVP Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** A script-led Hindi/Hinglish voice agent that runs SolarSquare's lead-qualification call over the Ozonetel browser toolbar, with a live operator console, ready for the 27 Nov 12:00 demo.

**Architecture:** One Python process. Audio comes in from a named input device (BlackHole A, or the laptop mic in local mode) and is streamed to Sarvam real-time STT, whose VAD events drive end-of-turn and barge-in. A deterministic call controller (SOP rules in code) consumes parser/LLM interpretations and returns which approved line to speak; lines are pre-generated WAVs, live acknowledgments and placeholder lines use Sarvam TTS. A FastAPI server hosts the operator console and pushes every event over SSE.

**Tech Stack:** Python 3.11+, `sarvamai>=0.1.37`, `sounddevice`, `numpy`, `scipy`, `fastapi`, `uvicorn`, `pyyaml`, `python-dotenv`, `pytest`, `pytest-asyncio`. Console: React 18 + TypeScript + Vite + Tailwind v4, reusing relay-ui's design system (`platform/relay/relay-ui/src/design-system`).

**Spec:** `docs/superpowers/specs/2026-11-26-voice-bot-poc-design.md`

**Deviation from spec (allowed by spec §7.2):** no LiveKit. Sarvam real-time STT already provides VAD events (`vad.speech_start`, `vad.speech_end`) and endpointed `transcript.final`, and the BlackHole bridge needs explicit device selection; a small custom loop is less risk than a framework in 20 hours.

## Global Constraints

- Branch: `feature/TECH-46-voice-bot-poc-lead-qualification-agent-with`, created only after TECH-46 is confirmed in ITT.
- Git author (local config): a local git identity. Commit messages: bullet points only, short, focused on why. **No co-author lines.**
- Secrets only in `.env` (git-ignored). `data/` (call records, recordings) and `samples/` git-ignored. Never commit customer recordings.
- The bot never says a price, saving, discount, GST rate, or subsidy amount/guarantee; recording notice in the opening; AI disclosure only when asked (`are_you_ai`), per Ashwin's decision 2026-11-26; confirm with legal before real customers (TECH-48); it never denies being an AI; it stops on "call mat karo".
- The bot never says a visit is "confirmed": the slot is "noted, the team will confirm on WhatsApp".
- Qualification decisions are made by code (`flow/rules.py`), never by the LLM.
- Gates in SOP order: bill ≥ ₹1,500 → govt meter → roof type → roof area ≥ 250 sq ft (1 gaj = 9 sq ft; 28 gaj passes) → ownership/NOC. Call ends at the first failed gate.
- Slots offered: `9:30–11:30 AM`, `12:30–2:30 PM`, `4–6 PM`, tomorrow.
- STT: `language_code="hi-IN"`, `mode="codemix"` (Hindi in Devanagari, English in Latin), `sample_rate=16000`, `encoding="linear16"`, `endpointing="vad"`, 100 ms chunks (3,200 bytes).
- TTS: `model="bulbul:v4-flash"`, `language_code="hi-IN"`, default speaker `ritu_hi_customer_warm` (overridable), `speech_sample_rate=24000`, wav. Cloned voice via `voice_cloning.convert(voice_id=...)` when `VOICE_ID` is set.
- LLM: `sarvam-105b`, `reasoning_effort=None`, `response_format={"type": "json_object"}`, `temperature=0.2`, `max_tokens=300`.
- Agent persona name from config `AGENT_NAME` (default `Pari`).
- UI: relay-ui's look — copy `relay-ui/src/design-system/` (tokens.css, primitives, theme-provider) and `src/lib/cn.ts`; follow its layout patterns (AppShell/TopBar, ThemeToggle, slide-over DetailDrawer, no modals). Do not import `@solar-square/relay-contracts`, auth or Relay features. Sentence case, Lucide icons, no emoji.

## Parallel Execution (three developer sessions)

| Track | Session | Tasks (in order) | Owns |
|---|---|---|---|
| A — call logic | `platform-9c` | 0 → 3 → 4 → 7 → 8 | `pyproject.toml`, `config.py`, `nlu/types.py`, `nlu/parsers.py`, `flow/`, `textsim.py`, `scoring.py`, `store.py`, `tests/personas/` |
| B — voice | `platform-97` | 1 → 2 → 5 → 6 → 9 | `audio/`, `speech/`, `nlu/interpreter.py`, `lines.py`, `content/`, `scripts/`, `session.py` |
| C — console | `platform-9e` | 10 (+ `events.py`) | `console/`, `app/`, `events.py`, `__main__.py` |

- Task 0 runs first (track A) and creates the feature branch with the scaffold. Tracks B and C then each work in their own git worktree on `feature/TECH-46-voice` and `feature/TECH-46-console`; track A continues on `feature/TECH-46-core`. All branch from `feature/TECH-46-voice-bot-poc-lead-qualification-agent-with`.
- Code only against the Interfaces blocks in this plan; never edit another track's files. If an interface must change, stop and ask the coordinator.
- Each finished task: tests pass, commit, report to the coordinator (`notification-f8`) with the commit hash and test output. The coordinator reviews and merges into the feature branch; tracks rebase on it before their next task.
- Task 11 (end to end) is run by the coordinator with the user.

## Review Focus

1. **Customer talks over the bot** → playback stops within ~200 ms and the interrupted line is marked as partly heard (Task 9 test `test_barge_in_stops_player`).
2. **Customer answers two questions at once** ("bill 3000 hai, lanter ki chhat") → both fields kept, bot skips the answered question (Task 4 test `test_skips_already_answered_stage`).
3. **Customer silent after a question** → re-prompt after 8 s, second silence ends the call as callback (Task 4 test `test_two_silences_end_as_callback`).
4. **LLM returns junk or times out** → controller treats it as "didn't understand", re-asks, and after 2 failed re-asks hands over; the call never crashes (Task 5 test `test_invalid_json_becomes_other`, Task 4 test `test_two_reasks_then_handover`).
5. **"Call mat karo" at any stage, including mid-pitch** → do-not-call line, call ends, outcome `do_not_call` (Task 3 test `test_dnc_phrases`, Task 4 test `test_dnc_from_any_stage`).

---

## File Structure

```
voice-agent/
  pyproject.toml  .env.example  .gitignore  README.md
  content/lead_qualification.yaml        # approved Hindi lines, tones, FAQ answers
  assets/lines/<voice>/<line_id>__<mood>__<n>.wav   # generated, git-ignored
  scripts/generate_lines.py  scripts/clone_voice.py  scripts/smoke_sarvam.py
  src/voice_agent/
    __main__.py          # starts the console server
    config.py            # Settings (env)
    audio/devices.py     # list/resolve devices (CLI)
    audio/io.py          # MicStream, Player, resampling
    audio/recorder.py    # stereo call recording
    speech/stt.py        # Sarvam real-time STT session → events
    speech/tts.py        # Sarvam TTS (speaker or cloned voice), cache
    nlu/types.py         # Intent, Sentiment, Interpretation
    nlu/parsers.py       # deterministic fast-path parsers
    nlu/interpreter.py   # LLM interpreter (JSON) + validation
    flow/record.py       # CallRecord, Turn, Outcome
    flow/rules.py        # SOP gate rules
    flow/controller.py   # the engine (script stages → replies)
    lines.py             # LineLibrary (load YAML, pick variant, audio path)
    scoring.py           # lead score
    store.py             # save/load calls
    events.py            # EventBus (pub/sub for SSE)
    session.py           # CallSession runtime (audio ↔ STT ↔ controller ↔ speech)
    textsim.py           # text-mode simulator CLI
    app/server.py  app/static/{index.html,app.js,styles.css,logo.webp}
  tests/ (mirrors src) + tests/personas/*.yaml
```

---

### Task 0: Confirm ticket, branch, scaffold

**Files:** Create `pyproject.toml`, `.gitignore`, `.env.example`, `src/voice_agent/__init__.py`, `src/voice_agent/config.py`, `tests/test_config.py`

**Interfaces:**
- Produces: `Settings` dataclass and `load_settings() -> Settings` with fields `sarvam_api_key: str`, `input_device: str | None`, `output_device: str | None`, `mode: Literal["bridge","local"]`, `tts_speaker: str = "ritu_hi_customer_warm"`, `voice_id: str | None`, `agent_name: str = "Pari"`, `stt_silence_ms: int = 500`, `no_input_timeout_s: float = 8.0`, `data_dir: Path = Path("data")`, `port: int = 8765`.

- [ ] **Step 1:** Confirm TECH-46 in ITT (assigned to Ashwin, active status, matches this work). Stop if not.
- [ ] **Step 2:** `git config user.name <name> && git config user.email <email>`; `git checkout -b feature/TECH-46-voice-bot-poc-lead-qualification-agent-with`.
- [ ] **Step 3:** Write `pyproject.toml` (src layout, deps from Tech Stack, `[tool.pytest.ini_options] asyncio_mode="auto"`, marker `live`), `.gitignore` (`.env`, `data/`, `samples/`, `assets/lines/`, `.venv/`, `__pycache__/`, `.DS_Store`), `.env.example` listing every `Settings` env var (`SARVAM_API_KEY`, `INPUT_DEVICE`, `OUTPUT_DEVICE`, `MODE`, `TTS_SPEAKER`, `VOICE_ID`, `AGENT_NAME`, `STT_SILENCE_MS`, `NO_INPUT_TIMEOUT_S`, `DATA_DIR`, `PORT`).
- [ ] **Step 4:** Test `test_load_settings_defaults_and_missing_key`: with only `SARVAM_API_KEY=x` set → defaults above; with no key → `RuntimeError` naming `SARVAM_API_KEY`.
- [ ] **Step 5:** Implement `load_settings()` (python-dotenv, then `os.environ`). `python -m venv .venv && .venv/bin/pip install -e '.[dev]' && .venv/bin/pytest` → PASS.
- [ ] **Step 6:** Commit (include `docs/` except anything under `samples/`).

---

### Task 1: Audio devices, mic stream, player (biggest risk first)

**Files:** Create `src/voice_agent/audio/devices.py`, `src/voice_agent/audio/io.py`, `tests/audio/test_io.py`

**Interfaces:**
- Produces:
  - `list_devices() -> list[dict]` and CLI `python -m voice_agent.audio.devices` printing index, name, in/out channels, default rate.
  - `resolve_device(name_or_index: str | None, kind: Literal["input","output"]) -> int | None` (case-insensitive substring match; `None` → system default; no match → `ValueError` listing devices).
  - `resample(pcm: np.ndarray, src_rate: int, dst_rate: int) -> np.ndarray` (int16 mono, `scipy.signal.resample_poly`).
  - `class MicStream`: `__init__(device: int | None, out_rate: int = 16000, chunk_ms: int = 100)`; `async def chunks() -> AsyncIterator[bytes]` yielding 16 kHz int16 mono chunks of exactly 3,200 bytes; `close()`. Captures at the device's default rate and resamples.
  - `class Player`: `__init__(device: int | None)`; `async def play(pcm: np.ndarray, rate: int) -> float` returns fraction played (1.0 if completed); `stop()` makes the current `play` return early; `is_playing: bool`; optional `on_chunk: Callable[[np.ndarray], None]` called with each 16 kHz chunk actually played (feeds the recorder).

- [ ] **Step 1:** Tests: `test_resample_48k_to_16k_length` (48,000 samples → 16,000 ±1); `test_resolve_device_substring` and `test_resolve_device_no_match_raises` (monkeypatch `sounddevice.query_devices`); `test_player_stop_returns_fraction` (monkeypatch `sounddevice.OutputStream` with a fake that consumes frames; call `stop()` midway → returned fraction between 0 and 1).
- [ ] **Step 2:** Run → FAIL. Implement. Run → PASS.
- [ ] **Step 3: Manual bridge check.** `python -m voice_agent.audio.devices` shows both BlackHole devices. Add `scripts/loopback_check.py`: plays a 1 kHz tone to `OUTPUT_DEVICE` while recording `INPUT_DEVICE` for 3 s and prints RMS. With Chrome output on BlackHole A, a YouTube video in Chrome → RMS clearly above silence on BlackHole A input. Record the working device names in `.env`.
- [ ] **Step 4:** Commit.

---

### Task 2: Sarvam adapters (STT, TTS, LLM)

**Files:** Create `src/voice_agent/speech/stt.py`, `src/voice_agent/speech/tts.py`, `scripts/smoke_sarvam.py`, `tests/speech/test_tts.py`

**Interfaces:**
- Produces:
  - `stt.py`: dataclasses `SpeechStarted()`, `SpeechEnded()`, `Partial(text: str)`, `Final(text: str)`, `SttError(message: str, fatal: bool)`; `class SttSession` with `async def run(audio: AsyncIterator[bytes]) -> AsyncIterator[SttEvent]`. Uses `AsyncSarvamAI(api_subscription_key=...)`, `client.speech_to_text_realtime_streaming.connect(language_code="hi-IN", mode="codemix", sample_rate=16000, encoding="linear16", endpointing="vad", silence_duration_ms=settings.stt_silence_ms, stream_type="fast")`; sends each chunk as `RealtimeAudioInput(audio=base64)`; maps events `vad.speech_start`→`SpeechStarted`, `vad.speech_end`→`SpeechEnded`, `transcript.partial`→`Partial`, `transcript.final`→`Final`, `error`→`SttError`. Reconnects once on a non-fatal drop.
  - `tts.py`: `TONES: dict[str, dict]` = `warm {pace 1.0, temperature 0.7, pitch 0.0}`, `enthusiastic {1.05, 0.85, 0.05}`, `empathetic {0.92, 0.6, -0.05}`, `calm {0.95, 0.5, 0.0}`, `brisk {1.1, 0.6, 0.0}`; `class Tts`: `__init__(settings)`; `def synth(text: str, tone: str = "warm") -> tuple[np.ndarray, int]` (int16 mono, rate). Speaker path: `client.text_to_speech.convert(text=..., language_code="hi-IN", model="bulbul:v4-flash", speaker=..., speech_sample_rate=24000, **TONES[tone])`, decode `response.audios[0]` (base64 wav). Cloned path when `voice_id`: `client.voice_cloning.convert(voice_id=..., text=...)`, decode `response.audio_b64 or response.audio`. In-memory cache keyed by `(voice, tone, text)`. `async def synth_async(...)` = `asyncio.to_thread(self.synth, ...)`.
  - LLM call lives in Task 5 (`interpreter.py`).

- [ ] **Step 1:** Test `test_synth_decodes_and_caches`: monkeypatch the client so `convert` returns a base64 wav of 2,400 zero samples at 24 kHz; two calls with same text → client called once, array length 2,400, rate 24,000.
- [ ] **Step 2:** Run → FAIL. Implement. Run → PASS.
- [ ] **Step 3: Live smoke** (`pytest`-independent): `python scripts/smoke_sarvam.py` → (a) synthesises "नमस्ते, मैं परी बोल रही हूँ" and plays it on the output device; (b) streams 10 s of the input device to STT and prints partial/final lines; (c) one LLM JSON call, prints round-trip ms. Note the printed latencies in the README.
- [ ] **Step 4:** Commit.

---

### Task 3: Fast-path parsers

**Files:** Create `src/voice_agent/nlu/types.py`, `src/voice_agent/nlu/parsers.py`, `tests/nlu/test_parsers.py`

**Interfaces:**
- Produces (`types.py`):
  - `class Intent(StrEnum)`: `ANSWER, QUESTION, CALLBACK, ASK_FAMILY, BUSY, NOT_INTERESTED, WRONG_NUMBER, DNC, CONFUSED, ALREADY_INSTALLED, COMPETITOR, OTHER`.
  - `class Sentiment(StrEnum)`: `POSITIVE, NEUTRAL, CONFUSED, BUSY, IRRITATED`.
  - `@dataclass Interpretation`: `intent: Intent`, `fields: dict[str, Any]`, `sentiment: Sentiment = NEUTRAL`, `faq_id: str | None = None`, `ack: str | None = None`, `source: Literal["parser","llm"] = "parser"`.
  - `FIELD_DOMAINS: dict[str, Any]` — the only allowed fields: `consent: bool`, `interested: bool`, `visit_ok: bool`, `bill_amount: int`, `bill_over_1500: bool`, `meter_status: {"self","family","other_name","not_sure","none","temporary","applied","will_apply"}`, `roof_type: {"rcc","tin_square","tin_round","tin_unknown","rbc","gattarpatti","other"}`, `roof_area_sqft: int`, `property_type: {"independent","apartment","society","commercial"}`, `noc_ok: bool`, `name_match: {"self","family","other"}`, `discom: str`, `city: str`, `pincode: str` (6 digits), `timeline: str`, `loan_interest: bool`, `subsidy_interest: bool`, `slot: {1,2,3}`, `slot_none_suits: bool`, `callback_time: str`.
- Produces (`parsers.py`):
  - `normalize(text: str) -> str` (lowercase, strip nukta so ज़→ज, collapse spaces, drop punctuation except `.`).
  - `parse_number(text: str) -> float | None` — digits (`3000`, `3,000`, `2.5`), Hindi/Roman words: units 1–10, common tens (बीस/bees 20, पच्चीस 25, तीस 30, पैंतीस 35, चालीस 40, पैंतालीस 45, पचास 50, साठ 60, सत्तर 70, पचहत्तर 75, अस्सी 80, नब्बे 90), multipliers सौ/sau ×100, हजार/hazaar/hajar ×1000, लाख/lakh ×100000, fractions डेढ़/dedh 1.5, ढाई/dhai 2.5, साढ़े/saadhe +0.5, पौने/paune −0.25.
  - `parse_global(text: str) -> Intent | None` — DNC (`call mat karo`, `कॉल मत करो`, `dobara call`, `don't call`, `बंद करो`), WRONG_NUMBER (`wrong number`, `galat number`, `गलत नंबर`, `maine enquiry nahi`), BUSY (`busy`, `abhi time nahi`, `बाद में`, `baad mein`), ASK_FAMILY (`beta`, `बेटे`, `papa`, `पापा`, `husband`, `wife` + `puch`/`पूछ`), ALREADY_INSTALLED (`already laga`, `पहले से लगा`), COMPETITOR (`tata power`, `adani`, `waaree`, `dusri company`), NOT_INTERESTED (`interested nahi`, `नहीं चाहिए`, `nahi chahiye`).
  - `parse_for_stage(stage: str, text: str) -> Interpretation | None` — returns only when confident: yes/no stages (`consent`, `interest`, `visit_ok`, `noc`, `loan`) via yes words (`हाँ`, `हां`, `haan`, `ji`, `जी`, `sahi`, `सही`, `bilkul`, `ok`, `theek`) and no words (`नहीं`, `nahi`, `na`, `mat`) — mixed yes+no → `None`; `bill` → `bill_amount` from `parse_number` (bare numbers < 100 with no multiplier are ignored); `roof_type` → keywords RCC (`rcc`, `लेंटर`, `लिंटर`, `lanter`, `lenter`, `concrete`, `कंक्रीट`, `slab`, `पक्की छत`), tin (`टीन`, `tin`, `पतरा`, `patra`, `shed`) + `square`/`चौकोर` / `round`/`गोल`, RBC (`rbc`, `ईंट`, `eit`, `brick`), `गट्टरपट्टी`/`gattarpatti`; `roof_area` → sq ft (`sqft`, `square feet`, `स्क्वायर फीट`), गज/gaj ×9, `A by B`/`A बाय B`/`A x B` → A×B; `slot` → `pehla/पहला/first/1/subah/सुबह`→1, `doosra/दूसरा/second/2/dopahar/दोपहर`→2, `teesra/तीसरा/third/3/shaam/शाम`→3; `pincode` → six digits after removing spaces. Global intents are checked first.

- [ ] **Step 1:** Tests (table-driven, both scripts): `test_parse_number` (`"teen hazaar"`→3000, `"साढ़े तीन हजार"`→3500, `"डेढ़ हजार"`→1500, `"पच्चीस सौ"`→2500, `"2,500"`→2500, `"2.5 हजार"`→2500); `test_bill_ignores_small_bare_numbers` (`"do"` at stage bill → `None`); `test_roof_types` (`"lanter wali chhat"`→rcc, `"टीन शेड गोल पाइप"`→tin_round, `"tin shed"`→tin_unknown, `"गट्टरपट्टी"`→gattarpatti); `test_roof_area` (`"30 गज"`→270, `"20 by 15"`→300, `"500 sqft"`→500); `test_slot_words` (`"दोपहर वाला"`→2); `test_dnc_phrases` (`"please call mat karo"` → DNC at every stage); `test_yes_no_mixed_returns_none` (`"haan nahi pata"`→None).
- [ ] **Step 2:** Run → FAIL. Implement. Run → PASS. Commit.

---

### Task 4: Call record, SOP rules, controller

**Files:** Create `src/voice_agent/flow/record.py`, `src/voice_agent/flow/rules.py`, `src/voice_agent/flow/controller.py`, `tests/flow/test_rules.py`, `tests/flow/test_controller.py`

**Interfaces:**
- Consumes: `Interpretation`, `Intent`, `Sentiment`, `parse_for_stage`, `parse_global` (Task 3); `LineLibrary` protocol (`line(line_id, mood, **values) -> Utterance`) — tests use a fake.
- Produces:
  - `record.py`: `class Outcome(StrEnum)`: `QUALIFIED, NOT_QUALIFIED, CALLBACK, WRONG_NUMBER, DO_NOT_CALL, HANDOVER, CALL_NOT_CONNECTED`; `@dataclass Turn(speaker: Literal["bot","customer"], text: str, at: float, line_id: str | None = None, sentiment: str | None = None, interrupted: bool = False, latency_ms: int | None = None)`; `@dataclass CallRecord(call_id: str, lead_name: str, started_at: float, stage: str, fields: dict, flags: list[str], attempts: dict[str,int], turns: list[Turn], outcome: Outcome | None = None, sub_outcome: str | None = None, ended_at: float | None = None, lead_score: int | None = None, summary: str | None = None, cost_inr: float = 0.0)` with `to_dict()`/`from_dict()`.
  - `rules.py`: `@dataclass GateResult(passed: bool | None, sub_outcome: str | None = None, flag: str | None = None, next_stage: str | None = None)` (`passed=None` = need more info); functions `check_bill(fields)`, `check_meter(fields)`, `check_roof_type(fields)`, `check_roof_area(fields)`, `check_property(fields)`. Sub-outcome strings exactly: `"Non Qualified - Bill Amount Insufficient"`, `"Non Qualified - No Govt Meter"`, `"Non Qualified - Tin Shed Round Pipe"`, `"Non Qualified - Roof Type Not Suitable"`, `"Non Qualified - Roof Area Below 250 sqft"`, `"Non Qualified - No NOC / Roof Ownership Issue"`, `"Future Follow Up"` (temporary/applied/will_apply meter), `"Routed - Society/Commercial"`. Flags: `"meter_other_name"`, `"meter_not_sure"`, `"bill_estimated"`, `"roof_area_unknown"`. Tin with unknown pipe → `next_stage="roof_pipe"`; apartment → `next_stage="noc"`.
  - `controller.py`: `STAGES = ["opening","interest","pitch","bill","meter","roof_type","roof_pipe","roof_area","property","noc","name_match","discom","location","timeline","finance","slot","close","callback_time","ended"]`; `@dataclass Utterance(line_id: str, text: str, tone: str, audio_path: Path | None)`; `@dataclass Reply(utterances: list[Utterance], end_call: bool = False, handover: bool = False)`; `class Controller`: `__init__(record: CallRecord, lines: LineLibrary, interpret: Callable[[str, CallRecord], Awaitable[Interpretation]])`, `start() -> Reply`, `async on_customer(text: str) -> Reply`, `on_silence() -> Reply`.
- Behaviour (decided here):
  - Each customer turn: `parse_global` → `parse_for_stage` → else `await interpret(text, record)`. Merge every valid field into `record.fields` regardless of stage; advance past stages whose fields are already filled.
  - Global intents at any stage: DNC → `dnc_close`, end `DO_NOT_CALL`; WRONG_NUMBER → `wrong_number_close`, end; BUSY/ASK_FAMILY/CALLBACK → `ask_callback_time` then `callback_close`, end `CALLBACK` (`"Call Back - Interested"`); NOT_INTERESTED → first time `retention`, re-ask; second time end `NOT_QUALIFIED`/`"Not Interested"`; ALREADY_INSTALLED → end `NOT_QUALIFIED`/`"Already Installed"`; COMPETITOR → end `NOT_QUALIFIED`/`"Lost to Competitor"`; QUESTION with `faq_id` → that FAQ line then re-ask current question (max 2 FAQs before `close`, then `faq_defer`).
  - No usable answer → `attempts[stage] += 1`; attempt 1 → same question, `mood="empathetic"` variant (rephrase); attempt 2 → `handover` line, `Reply(handover=True, end_call=True)`, outcome `HANDOVER`.
  - Sentiment `IRRITATED` twice in the call → handover. Sentiment chooses mood: IRRITATED/CONFUSED → `empathetic`, BUSY → `brisk`, else `normal`.
  - Failed gate → `nq_close` line, end `NOT_QUALIFIED` with the gate's sub-outcome; `Future Follow Up` and `Routed` end as `CALLBACK`.
  - Slot chosen → `close_recap` (values: slot label) → `any_questions`; answer no/none → `goodbye`, end `QUALIFIED`/`"Meeting Scheduled"`. `slot_none_suits` → `ask_callback_time` → `CALLBACK`.
  - `on_silence()`: first time `reprompt` + same question; second time `silence_close`, end `CALLBACK` / `"No response"`.
  - An `ack` from the interpreter is spoken before the next line only if it contains none of the digits/words in `BANNED_ACK_TERMS` (`₹`, `rupaye`, `रुपये`, `discount`, `subsidy`, `सब्सिडी`, `GST`, `free`, `guarantee`, `गारंटी`, `%`) except digits the customer said this turn.

- [ ] **Step 1:** `tests/flow/test_rules.py`: each gate at its boundary — bill 1499 fail / 1500 pass; `bill_over_1500=True` without amount → pass + `bill_estimated`; meter `none` fail, `temporary` → Future Follow Up, `other_name` pass + flag; roof `tin_unknown` → next_stage `roof_pipe`; area 249 fail / 250 pass / missing → pass + `roof_area_unknown`; `apartment` + `noc_ok=False` fail; `society` → Routed.
- [ ] **Step 2:** `tests/flow/test_controller.py` with a `FakeLines` (returns `Utterance(line_id, line_id, "warm", None)`) and a scripted `fake_interpret`: `test_happy_path_qualifies` (opening→…→slot 2→no questions → `QUALIFIED`, `"Meeting Scheduled"`, fields bill 3000, roof rcc, area 400, slot 2); `test_skips_already_answered_stage` ("bill 3000 hai, lanter ki chhat" fills bill+roof_type → next line asks meter, then skips roof_type); `test_bill_below_threshold_ends_nq`; `test_dnc_from_any_stage` (DNC during `pitch`, `roof_area`, `slot`); `test_ask_family_becomes_callback`; `test_two_reasks_then_handover`; `test_two_silences_end_as_callback`; `test_faq_then_reask` (QUESTION + faq_id `visit_free` → utterances `[faq_visit_free, ask_<current>]`); `test_ack_with_banned_term_dropped`.
- [ ] **Step 3:** Run → FAIL. Implement. Run → PASS. Commit.

---

### Task 5: LLM interpreter

**Files:** Create `src/voice_agent/nlu/interpreter.py`, `tests/nlu/test_interpreter.py`

**Interfaces:**
- Consumes: `Interpretation`, `FIELD_DOMAINS`, `CallRecord`; FAQ index `dict[str, str]` (id → one-line description) from `LineLibrary.faq_index()` (Task 6).
- Produces: `class Interpreter`: `__init__(chat: Callable[[list[dict]], str], faq_index: dict[str,str], timeout_s: float = 2.5)`; `async def __call__(text: str, record: CallRecord) -> Interpretation`; `validate(raw: str) -> Interpretation` (module function); `sarvam_chat(settings) -> Callable[[list[dict]], str]` wrapping `SarvamAI.chat.completions(model="sarvam-105b", messages=..., reasoning_effort=None, response_format={"type":"json_object"}, temperature=0.2, max_tokens=300)` → `choices[0].message.content`, called via `asyncio.to_thread`.
- Prompt (system): the bot's role; the current stage and the exact question just asked; allowed intents, sentiments, fields with domains (from `FIELD_DOMAINS`); the FAQ index; collected fields; last 6 turns; rules: return JSON only `{intent, fields, sentiment, faq_id, ack}`; `ack` is ≤ 8 words of Hinglish that only repeats what the customer said (no prices, offers, promises), or null; never decide qualification; numbers as integers. Accuracy rules adapted from `docs/system prompt.txt` (never invent prices, savings, subsidy, warranty, timelines).

- [ ] **Step 1:** Tests: `test_valid_json_parsed` (fields kept, intent ANSWER, source `llm`); `test_unknown_fields_and_bad_values_dropped` (`roof_type:"marble"`, `foo:1` dropped; `bill_amount:"3000"` coerced to 3000); `test_invalid_json_becomes_other` (`"sorry"` → Intent.OTHER, no fields); `test_timeout_becomes_other` (chat sleeps 3 s, timeout 0.1 s → OTHER); `test_prompt_contains_stage_and_faq_ids` (capture messages passed to `chat`).
- [ ] **Step 2:** Run → FAIL. Implement. Run → PASS.
- [ ] **Step 3 (live, `-m live`):** `test_live_hinglish_bill` sends "bill toh around teen hazaar aata hai MSEDCL ka" → `bill_amount==3000`, `discom` contains "MSEDCL"; print latency. If median > 800 ms over 5 runs, note it in README for the Gemini fallback decision.
- [ ] **Step 4:** Commit.

---

### Task 6: Line library content, loader, audio generation, voice cloning

**Files:** Create `content/lead_qualification.yaml`, `src/voice_agent/lines.py`, `scripts/generate_lines.py`, `scripts/clone_voice.py`, `tests/test_lines.py`

**Interfaces:**
- Produces: YAML schema
  ```yaml
  tones: {warm: ..., ...}          # optional override of tts.TONES
  lines:
    - id: ask_bill
      tone: warm
      text:
        normal: ["...", "..."]     # 1–3 variants
        empathetic: ["..."]        # optional
        brisk: ["..."]             # optional
  faq:
    - id: visit_free
      describe: "Is the visit free / any charge"
      tone: calm
      text: {normal: ["..."]}
  ```
  `class LineLibrary`: `load(path: Path, voice_key: str, assets_dir: Path) -> LineLibrary`; `line(line_id: str, mood: str = "normal", **values) -> Utterance` (falls back to `normal`; rotates variants; formats `{name}`, `{slot}`, `{agent}`; `audio_path` set only for lines without placeholders and whose wav exists); `faq_index() -> dict[str, str]`; `all_static() -> list[tuple[str, str, int, str, str]]` (id, mood, n, tone, text) for generation.
- Required line ids: `greet` ({name}), `opening` (recording notice + "is now a good time"; no AI disclosure unless asked), `ask_interest`, `pitch` (two free visits; no figures), `ask_visit_ok`, `retention`, `ask_bill`, `ask_bill_over_1500`, `ask_meter`, `ask_roof_type`, `ask_roof_pipe`, `ask_roof_area`, `ask_property`, `ask_noc`, `ask_name_match`, `ask_discom`, `ask_location`, `ask_timeline`, `ask_finance`, `offer_slots`, `close_recap` ({slot}; "noted, team will confirm on WhatsApp, keep roof access ready"), `any_questions`, `goodbye`, `faq_defer`, `nq_close`, `ask_callback_time`, `callback_close`, `wrong_number_close`, `dnc_close`, `reprompt`, `silence_close`, `handover`. FAQ ids: `visit_free`, `visit_process`, `subsidy_process`, `emi_available`, `monsoon`, `maintenance`, `roof_safety`, `why_solarsquare`, `warranty_general`, `installation_time`.
- Content rules: Hindi in Devanagari, English words in Latin; one or two short sentences; claims only from KB §31 safe answers and the LRM pitch minus prices/discounts/GST/subsidy amounts/insurance; every `ask_*` line ends with exactly one question.

- [ ] **Step 1:** Tests: `test_all_required_ids_present` (load the real YAML); `test_placeholders_filled` (`opening` with name "Pankaj" contains "Pankaj"); `test_mood_fallback_and_rotation`; `test_no_banned_terms_in_content` (no `₹`, `%`, `GST`, `डिस्काउंट`, `discount`, `गारंटी`, `guarantee`, `78,000`, `insurance`, `बीमा` anywhere in the YAML).
- [ ] **Step 2:** Draft `content/lead_qualification.yaml` from `docs/` sources. Run → PASS.
- [ ] **Step 3:** `scripts/generate_lines.py [--voice speaker|clone] [--only id,...]` writes `assets/lines/<voice_key>/<id>__<mood>__<n>.wav` via `Tts.synth`, skipping existing files unless `--force`; prints characters used and ₹ estimate (₹2/1,000 chars). `scripts/clone_voice.py path/to/clip.wav --name <name>` calls `client.voice_cloning.create_voice(file=f, name=..., language="hi-IN")` and prints `created.data.voice_id` to put in `.env`.
- [ ] **Step 4:** Generate with the built-in speaker; listen to every line (`afplay`); fix text/tone; regenerate with `--only`. Commit (YAML and scripts only; wavs are git-ignored).

---

### Task 7: Text simulator and persona tests

**Files:** Create `src/voice_agent/textsim.py`, `tests/personas/*.yaml`, `tests/test_personas.py`

**Interfaces:**
- Consumes: `Controller`, `LineLibrary`, `Interpreter`, `CallRecord`.
- Produces: CLI `python -m voice_agent.textsim --name Pankaj [--offline]` (type customer lines; prints bot line text, stage, fields, outcome; `--offline` uses parsers only with an interpreter that returns OTHER). Persona YAML: `{name, lines: [customer text...], expect: {outcome, sub_outcome, fields: {...}}}`.

- [ ] **Step 1:** Write personas (all solvable by parsers, offline): `happy`, `bill_too_low`, `round_pipe`, `apartment_no_noc`, `ask_my_son`, `wrong_number`, `dnc_mid_pitch`, `busy`, `two_answers_at_once`, `society_routed`. `tests/test_personas.py` parametrised over the files runs the controller offline and asserts `expect`.
- [ ] **Step 2:** Run → fix controller/parsers until PASS. Add a `-m live` variant that runs the same personas through the real interpreter. Commit.

---

### Task 8: Lead score and call store

**Files:** Create `src/voice_agent/scoring.py`, `src/voice_agent/store.py`, `tests/test_scoring.py`, `tests/test_store.py`

**Interfaces:**
- Produces: `lead_score(record: CallRecord) -> int` (0–100); `async summarize(record, chat) -> str` (one LLM call after the call: interest level, objections, overall sentiment, ≤ 60 words); `class CallStore(data_dir: Path)`: `save(record: CallRecord) -> Path` (`data/calls/<call_id>/record.json`), `recording_path(call_id) -> Path` (`.../recording.wav`), `list() -> list[dict]` (id, name, started_at, outcome, sub_outcome, score), `load(call_id) -> CallRecord`.
- Score (decided here): 0 if outcome is NOT_QUALIFIED/WRONG_NUMBER/DO_NOT_CALL; else bill (≥ 8,000 → 30, ≥ 4,000 → 25, ≥ 2,500 → 20, ≥ 1,500 → 12, estimated → 10) + roof (rcc 15, tin_square 10) + area (≥ 500 → 15, ≥ 250 → 10, unknown → 5) + timeline mentions "abhi/turant/is mahine/1 mahine" → 15, "3 mahine" → 10, other → 5 + loan or subsidy interest → 5 + slot booked → 20; minus 10 if two or more irritated turns; clamp 0–100.

- [ ] **Step 1:** Tests: `test_score_happy_lead` (bill 4,000, rcc, 400 sq ft, timeline "is mahine", slot 1 → 25+15+10+15+20 = 85); `test_score_zero_for_nq`; `test_store_roundtrip_and_list` (tmp_path).
- [ ] **Step 2:** Run → FAIL. Implement. Run → PASS. Commit.

---

### Task 9: Call session runtime, recorder, event bus

**Files:** Create `src/voice_agent/events.py`, `src/voice_agent/audio/recorder.py`, `src/voice_agent/session.py`, `tests/test_session.py`

**Interfaces:**
- Consumes: `MicStream`, `Player`, `SttSession`, `Tts`, `Controller`, `LineLibrary`, `Interpreter`, `CallStore`, `lead_score`, `summarize`.
- Produces:
  - `events.py`: `class EventBus`: `publish(type: str, data: dict)`, `subscribe() -> AsyncIterator[dict]`, keeps last 500 events for late subscribers. Event types: `call.started`, `stage`, `partial`, `turn`, `fields`, `sentiment`, `latency`, `outcome`, `handover`, `call.ended`, `error`.
  - `recorder.py`: `class Recorder(path: Path, rate: int = 16000)`: `add_customer(chunk: bytes)`, `add_bot(pcm: np.ndarray)`, `close()` → stereo wav (L customer, R bot); bot samples are drained in step with customer chunks so both channels stay aligned.
  - `session.py`: `class CallSession`: `__init__(settings, bus, store, lines, interpreter, tts, mic_factory, player, stt_factory)`; `async run(lead_name: str) -> CallRecord`; `stop()`; `take_over()` (handover by operator). Loop: speak `controller.start()`; consume STT events — `SpeechStarted` while `player.is_playing` → `player.stop()`, mark last bot turn `interrupted=True`; `Partial` → publish; `Final` → append customer turn, `await controller.on_customer(text)`, speak reply; no `SpeechStarted` within `no_input_timeout_s` after the bot finishes → `controller.on_silence()`. Speaking: for each `Utterance`, play `audio_path` wav if present else `await tts.synth_async(text, tone)`. Latency per turn = time from `SpeechEnded` to first audio frame; published and stored on the bot turn. Cost estimate: STT seconds × ₹0.49/60 + live TTS chars × ₹2/1,000 + LLM tokens × ₹10/1M input, ₹25/1M output. On end: score, summary, save, publish `call.ended`.

- [ ] **Step 1:** Tests with fakes (fake STT yielding scripted events, fake player recording calls, FakeLines): `test_barge_in_stops_player` (SpeechStarted during playback → `player.stop` called, bot turn `interrupted`); `test_final_drives_controller_and_publishes_turns`; `test_silence_timeout_calls_on_silence` (timeout 0.05 s); `test_session_saves_record_on_end` (tmp store; outcome present; `call.ended` published); `test_recorder_writes_stereo` (1 s customer + 0.5 s bot → 16,000 frames, 2 channels).
- [ ] **Step 2:** Run → FAIL. Implement. Run → PASS. Commit.

---

### Task 10: Operator console (UI)

**Files:** Create `src/voice_agent/app/server.py`, `src/voice_agent/events.py`, `src/voice_agent/__main__.py`, `tests/app/test_server.py`, and the `console/` Vite app (`console/package.json`, `console/vite.config.ts` with dev proxy `/api` → `http://localhost:8765`, `console/src/design-system/` copied from relay-ui, `console/src/features/call/*`, `console/src/features/history/*`). FastAPI serves `console/dist` at `/` when built; all JSON/SSE routes live under `/api`.

**Interfaces:**
- Consumes: `EventBus`, `CallSession`, `CallStore`.
- Produces: `python -m voice_agent` → `http://localhost:8765`. Routes: `GET /` console (built `console/dist`); `GET /api/events` (SSE, `text/event-stream`, one JSON event per message); `POST /api/calls` `{lead_name}` → starts a session (409 if one is running); `POST /api/calls/current/stop`; `POST /api/calls/current/takeover`; `GET /api/calls` (history); `GET /api/calls/{id}` (record JSON); `GET /api/calls/{id}/recording` (wav); `GET /api/health` (mode, devices, voice, Sarvam key present).
- Console layout (decided here; relay-ui look and primitives):
  - Top bar (relay-ui TopBar style): product name "Voice agent", theme toggle, mode pill (Bridge / Local), status pill (Idle / On call / Handover / Ended), devices and voice in small muted text.
  - Start panel: lead name input, "Start call" button; while on call: "End call" and "Take over" buttons.
  - Left column — live transcript: bot and customer bubbles, grey partial text while the customer speaks, sentiment chip on customer turns, "interrupted" marker, latency (ms) under each bot turn.
  - Right column — stage tracker (all stages, each pending / passed / failed / skipped), lead record (fields filling in live, flags as warning chips), outcome card (outcome + sub-outcome + lead score 0–100 + summary when ended), call stats (avg/max latency, estimated cost ₹).
  - History page — relay-ui table primitive (time, name, outcome pill, score); clicking a row opens the saved call in a slide-over DetailDrawer (transcript, record, outcome, audio player for the recording).
  - relay-ui tokens, light + dark via its theme provider, works at 1280 px and on a phone.

- [ ] **Step 1:** Tests (`fastapi.testclient`): `test_health`; `test_start_call_409_when_running` (fake session factory); `test_calls_list_and_get` (seed store in tmp_path); `test_events_stream_sends_published_event`.
- [ ] **Step 2:** Run → FAIL. Implement server. Run → PASS.
- [ ] **Step 2b:** `console/`: `npm install`, copy relay-ui design system, build the call page and history page; `npm run build` passes `tsc --noEmit`.
- [ ] **Step 3:** Build the console against a replay: `python -m voice_agent --replay data/calls/<id>/record.json` publishes a saved call's turns with their original timing, so the UI can be built and checked without a live call. Check light/dark and phone width.
- [ ] **Step 4:** Commit.

---

### Task 11: End-to-end in local and bridge mode, demo runbook

**Files:** Modify `README.md`

- [ ] **Step 1: Local mode** (`MODE=local`, laptop mic, headphones to avoid echo): run 3 personas live by voice; fix issues; note per-turn latency.
- [ ] **Step 2: Bridge mode:** Chrome output → BlackHole A, toolbar mic → BlackHole B, `.env` devices set; call the test phone from the toolbar; run happy, ask-my-son and DNC personas end to end. Check: recording has both channels, outcome and score saved, console shows everything live.
- [ ] **Step 3:** Regenerate all lines in the cloned voice (`VOICE_ID` set, `generate_lines.py --voice clone --force`) and repeat one bridge call. Keep the built-in voice if the clone sounds worse.
- [ ] **Step 4:** README: setup, `.env`, device routing (with the macOS steps), running the console, demo script (3 calls from spec §8), fallback to local mode, cost per call from the stats.
- [ ] **Step 5:** Full test run `pytest` → PASS. Commit. Code freeze 11:00 on 27 Nov.

---

### Optional (only if Task 5 shows median LLM latency > 800 ms)

Add `gemini_chat(settings)` with the same `Callable[[list[dict]], str]` shape using the company Gemini key and `LLM_PROVIDER=gemini`; no other code changes.
