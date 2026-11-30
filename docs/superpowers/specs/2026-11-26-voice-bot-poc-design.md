# Voice Bot POC — Design (TECH-46)

Date: 2026-11-26 · Demo: 2026-11-27, 12:00 PM (live, hackathon judging)

## 1. Intent

Build an AI voice agent that makes a SolarSquare **lead-qualification call** in Hindi/Hinglish over a
real phone line, end to end, and books a design-expert roof visit for qualified leads. It is our entry
for the AI Voice Agent Hackathon ("Building Future of Conversation Intelligence"), and the first step
of the Epic "AI Voice Agent for Customer Calls".

Why: reach every lead faster with a caller that follows the SOP exactly, never over-promises, and
produces a structured lead record plus a transcript we can score.

## 2. Goals (= the judging criteria)

| Criterion | Target for the demo |
|---|---|
| Getting the job done | Correct outcome and correct lead details on every scripted test call |
| Speed | Bot starts replying < 1 s after the customer stops (typical) |
| Natural conversation | Team member's cloned voice; per-line tone; acknowledges what the customer said |
| Robustness | Handles code-mixing, interruptions, silence, "ask my son", irritation; hands over to a human when stuck |
| Cost | ~₹2–3 per call; whole project inside ₹10,000 |

Also wanted by the user:
- The bot **starts from the script but adapts** to the conversation.
- It **keeps context** for the whole call.
- A **live transcript** during the call, saved afterwards for analysis and **lead scoring**.

## 3. Non-goals (this POC)

- SIP / Ozonetel trunk integration, Relay integration (TECH-47)
- Production deployment, concurrency, retry cadence (5-call cadence), real slot availability (TECH-48)
- The two confirmation journeys (Dev confirmation, Meeting confirmation) (TECH-48)
- Actually sending the WhatsApp location request

## 4. Anti-goals (failure even if it "works")

- The bot states any price, saving, discount, GST figure or subsidy amount/guarantee (hackathon rule).
- The bot claims to be human, denies being an AI when asked, or skips the recording notice.
- The bot keeps talking after "call mat karo".
- A qualification decision made by the LLM's judgement instead of the SOP rules.
- Calls to real customers (test numbers only).

## 5. Constraints

- ~22 hours to demo. Single developer machine (macOS laptop).
- Budget ₹10,000 total for AI services.
- Telephony: the user's own Ozonetel agent login in the browser toolbar (WebRTC). No SIP.
- Source material in `docs/`: `SOP.xlsx`, `LRM PITCH- Refined.docx`, `FAQ - Solar Square (LRM).docx`,
  hackathon brief. Sample call recordings: Google Drive folder linked from `SOP.xlsx` → Sample_Recordings.

## 6. Approaches considered

| | Approach | Trade-off |
|---|---|---|
| A | Pure script, keyword matching, no LLM | Cheapest and predictable, but breaks on real Hinglish answers and cannot handle questions. |
| **B (chosen)** | **Script-led; LLM only interprets the customer and picks the next move; every claim comes from approved, pre-generated lines; short live acknowledgments allowed** | Fast (pre-generated audio), cheap, can't invent claims, rules stay auditable. Less free-form than C; coverage depends on the line library. |
| C | LLM-led free conversation guided by script + FAQ | Most natural, but can hallucinate/over-promise, 3–4× cost, slower, hard to sign off. |

The user chose B: "start with the script, but the AI adapts, keeps context, live transcript."

## 7. How it works

### 7.1 Audio path (demo setup)

```
Test phone ─▶ Ozonetel ─▶ Agent toolbar in Chrome (user's login, WebRTC)
                              │ Chrome output → BlackHole A      ▲ Chrome mic ← BlackHole B
                              ▼                                   │
                         Bot input (BlackHole A)        Bot output (BlackHole B)
```
Two virtual audio devices (BlackHole). A macOS Multi-Output Device lets the operator monitor the call.
The bot must open its input/output devices explicitly (not the system defaults).

**Handover to a human (designer's call):** the bot plays a hand-off line, marks the call `handover`,
stops speaking and listening, and the live view shows HANDOVER. For the demo that is enough; a real human
takeover (switching the toolbar's mic from BlackHole B to the operator's mic) is attempted only if time
allows.

**Demo venue (designer's call):** the demo runs from this same laptop with the same toolbar login and
BlackHole setup. Fallback if the venue network or toolbar fails: **local mode** — the bot uses the laptop
mic and speaker directly (same logic, no phone line).

### 7.2 Components

- **Voice pipeline:** LiveKit Agents (Python) for VAD, end-of-turn detection, interruption handling and
  audio I/O. (Builder may swap in a lighter custom loop if device selection with LiveKit console mode
  proves awkward — see risks.)
- **Speech-to-text:** Sarvam real-time streaming STT (`hi-IN`, code-mixed), partial transcripts.
- **Text-to-speech:** Sarvam. Pre-generated lines in the cloned voice (Instant Voice Cloning) or a
  built-in Hindi customer voice as fallback; live acknowledgments via streaming TTS with the same voice.
- **Interpreter (LLM):** Sarvam 105B by default; Gemini Flash (company key, as used by DialogIQ) as
  fallback if Sarvam is too slow. Swappable by config.
- **Call controller (code):** the state machine, SOP rules, call record, outcome.
- **Live view:** a local web page showing transcript, call record, sentiment and outcome in real time.

### 7.3 One turn

1. Customer finishes speaking → final transcript.
2. **Fast path:** deterministic parsers try first (yes/no words, numbers incl. Hindi number words,
   roof keywords, slot numbers). If confident → skip the LLM.
3. Otherwise the **interpreter** gets: current stage, call record, recent transcript, the list of
   allowed moves and the FAQ index. It returns structured JSON only, e.g.
   `{fields: {bill: 3000, discom: "MSEDCL"}, intent: "answer|question|callback|ask_family|busy|
   not_interested|wrong_number|dnc|confused|other", sentiment: "positive|neutral|confused|busy|
   irritated", faq_id: "...|null", ack: "Achha, teen hazaar ka bill, theek hai."}`
4. The **controller** validates the JSON, applies SOP rules, updates the call record, and chooses the
   next move: next question, re-ask/rephrase, FAQ answer, objection line, callback capture, handover,
   or close. The LLM never decides qualification.
5. Bot speaks: optional live `ack` (only allowed to echo the customer's own facts — no claims), then the
   chosen **pre-generated line** in the variant matching sentiment (normal / empathetic / brisk).

### 7.4 Call flow (Lead qualification → book design-expert roof visit)

Order follows the SOP; the call ends at the first failed gate.

| # | Stage | Pass / fail rule |
|---|---|---|
| 0 | Opening: greet by name, say the call is recorded, ask if it's a good time. AI disclosure only when asked (`are_you_ai`), per Ashwin's decision 2026-11-26; confirm with legal before real customers (TECH-48) | busy → capture callback time; wrong number → apologise, end; DNC → end |
| 1 | Interest check ("solar explore kar rahe the?") | denies enquiry → Wrong Number; not interested → one retention line, then Not Interested; already has solar → Already Installed; mentions another provider → Lost to Competitor |
| 2 | Short pitch: free 2-visit process (feasibility + design, then expert) — **no prices, discounts, GST or subsidy figures** | — |
| 3 | Gate: monthly bill | < ₹1,500 → NQ "Bill Amount Insufficient". If unknown, ask binary "₹1,500 se zyada aata hai?" |
| 4 | Gate: government meter | none → NQ "No Govt Meter" (see 7.6 for other answers) |
| 5 | Gate: roof type | RCC/lanter/concrete slab or tin shed with square pipe → pass; tin shed round pipe → NQ "Tin Shed Round Pipe"; RBC/brick slab, gattarpatti → NQ "Roof Type Not Suitable" |
| 6 | Gate: roof area | < 250 sq ft (< 28 gaj) → NQ "Roof Area Below 250 sqft" |
| 7 | Gate: independent house / apartment | apartment without roof ownership and no NOC → NQ "No NOC / Roof Ownership Issue" |
| 8 | Info: property & meter in own/immediate-family name; DISCOM; city/pincode; timeline; loan / PM Surya Ghar interest | informational only |
| 9 | Slot: three slots tomorrow (9:30–11:30, 12:30–2:30, 4–6) | chosen → Meeting Scheduled; none suits → Call Back - Interested. No scheduling system is connected, so the bot says the slot is **noted and the team will confirm on WhatsApp** — never "confirmed" (knowledge-base rule) |
| 10 | Close: recap slot, roof access reminder, "any questions?" (max 2) | end |

At any point: off-script question → approved FAQ answer or "expert visit par detail mein batayenge";
"ask my son" / busy → callback capture; "call mat karo" → DNC immediately; stuck (2 failed re-asks on
the same question, or repeated irritation) → handover.

### 7.5 Outcomes

Top-level outcome (hackathon set) + SOP sub-outcome:

| Outcome | SOP sub-outcomes |
|---|---|
| qualified | Meeting Scheduled |
| not_qualified | the NQ reasons above; Already Installed; Not Interested; Lost to Competitor |
| callback | Call Back - Interested; Future Follow Up |
| wrong_number | Wrong Number |
| do_not_call | Do Not Call |
| (plus) | handover; Language Issue; Call Not Connected |

### 7.6 Rules the SOP leaves open — designer's calls (confirm with sales later)

- Meter: self or family name → pass; someone else's name → pass, flagged; not sure → pass, flagged;
  temporary meter / applied / will apply within 30 days → Future Follow Up.
- Roof area unknown → ask in gaj or rough length × width; still unknown → pass, flagged "verify at visit".
- `≥ ₹1,500` passes (SOP), although the pitch says "greater than".

- Property type: independent house → continue; apartment → NOC gate; **housing society or commercial →
  capture type, tell the customer the right team will call, outcome `callback` / sub-outcome
  "Routed - Society/Commercial"** (the SOP is residential-only).

### 7.7 Line library (the "script")

- Built from the pitch doc, with all price/discount/GST/subsidy/insurance claims removed, plus approved
  short FAQ and objection answers (taken from the FAQ doc, voice-short, 1–2 sentences, claim-free).
- Hindi words in Devanagari, English words in Latin script (Sarvam quality guidance).
- Each line has: id, stage, text, tone tag (warm / enthusiastic / empathetic / calm / brisk), and 1–3
  variants. Tone tag maps to TTS settings (style persona, temperature, pace, pitch).
- All lines pre-generated to audio files once; regenerated per line until they sound right.
- Dynamic parts (customer name, chosen slot) use live TTS in the same voice.
- **Voice:** Sarvam Instant Voice Cloning is available on pay-as-you-go (₹2 / 1,000 chars; streaming in
  beta). Build and test the whole library with a built-in voice (`ritu_hi_customer_warm` or similar) first,
  then regenerate everything in the cloned voice once the clip arrives (cost ~₹50 per full regeneration).
  If cloned audio quality is poor, demo with the built-in voice.
- **Sources for lines:** factual FAQ answers come from `SolarSquare_knowledgebase.md.txt` §31 and its
  "safe response" phrasings (already hedged, claim-free), shortened for voice and written in Hinglish;
  objection handling and sales tone come from the LRM FAQ and pitch. `system prompt.txt` is a chat-advisor
  prompt for inbound enquiries (LLM-led, English, collects email); it is not used as-is — its accuracy
  rules feed the interpreter's instructions and the line review checklist.
- **FAQ coverage (designer's call):** ~10 approved short answers — is the visit free; what happens at the
  visit; subsidy process (steps, no amounts); EMI/loan available (no figures); works in monsoon/cloudy;
  maintenance; roof safety/leakage; why SolarSquare vs local vendor; warranty (in general terms); how
  long installation takes. Anything else → "expert visit par detail mein batayenge".

### 7.8 Context, transcript and lead scoring

- **Call record** (single object per call): stage, collected fields + flags, attempts per question,
  sentiment per turn, interruptions/silences counters, outcome, sub-outcome, timestamps.
- **Transcript:** every turn with speaker, text, timestamp, sentiment; streamed to the live view and
  saved as JSON together with the call record and a recording of both sides.
- **Lead score (0–100)** after the call: rule-based from the collected fields (bill size, roof, ownership,
  timeline, loan interest), plus an LLM post-call summary (interest level, objections, overall sentiment).
- Later (not required for demo): upload recordings to DialogIQ for its existing lead-quality scoring.

### 7.9 Latency budget (target, typical)

End-of-turn detection ~300–500 ms → fast-path parse ~0 ms *or* interpreter ~300–600 ms → pre-generated
audio starts immediately (live ack streams in ~150–250 ms). Every stage is logged per turn.

### 7.10 Cost

~₹1–2 STT + ~₹0.5 live acks + ~₹0.1–0.5 interpreter ≈ ₹2–3 per call. Plan: ~₹300 line generation,
~₹200 transcribing sample recordings, ~₹2,500 for ~1,000 test calls, ~₹500 voice cloning → ~₹3,500.
Sarvam pay-as-you-go (do not buy the ₹9,999 Pro plan).

## 8. Demo plan

1. Live call from a test phone: happy path → qualified, slot booked; live view shows transcript, fields
   filling in, sentiment, outcome and lead score.
2. Robustness call: code-mixed answers, an interruption, "beta se puchna padega" → callback.
3. Disqualification call (bill < ₹1,500) and a "call mat karo" → DNC.
4. Show latency per turn and cost per call.

Test personas (scripted, played by teammates): happy, busy, irritated, confused, ask-my-son, wrong
number, DNC, bill too low, round-pipe tin shed, apartment without NOC, off-script subsidy question.

## 9. Risks

| Risk | Mitigation |
|---|---|
| Audio device routing with LiveKit console mode | Spike the BlackHole bridge first (hour 1); fallback to a custom loop with explicit devices |
| Sarvam 105B too slow as interpreter | Fast-path parsers; switch to Gemini Flash by config |
| Toolbar echo cancellation/noise suppression degrades bot audio | Test early; adjust toolbar/Chrome audio settings |
| Cloned voice quality from a phone recording | Record a clean 15 s clip in a quiet room instead |
| Sarvam STT on 8 kHz telephony audio | Test with sample recordings early |

## 10. Prerequisites (user)

- Valid ITT ticket confirmed: TECH-46 (branch `feature/TECH-46-voice-bot-poc-lead-qualification-agent-with`).
- Sarvam account + API key (pay-as-you-go, credits added). Optional: Gemini key for fallback.
- Two BlackHole devices installed; Ozonetel toolbar login works in Chrome; a test phone/number.
- Clean 15 s voice clip from the team member whose voice is cloned, with their consent.
- A few sample recordings downloaded from the Drive folder.

## 11. Built for more flows

The call controller is a generic engine; each call flow is a **script definition** (stages, rules, line
library, outcomes) that the engine runs. Lead qualification is the first script. The other hackathon
challenges (appointment/service-slot confirmation, rating collection, then service scheduling and
post-meeting follow-up) are added later as new scripts, not new engines. Only the qualification script is
built for the demo.

## 12. Left to the builder

Repo layout, module boundaries, exact prompts, parser implementation, live-view tech, file formats for
call records, test harness shape — keep it simple (one Python project, `.env` for keys, git-ignored).
