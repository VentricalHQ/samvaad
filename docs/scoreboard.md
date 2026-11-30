# The scoreboard (Phase 0)

The scoreboard gives every listener the same three numbers on the same fixed set of turns, so any change can be judged against the same yardstick. It is Phase 0 of the [roadmap](roadmap.md).

| Number | What it is |
|---|---|
| **Error rate** | Corpus WER and CER (total edits over total reference words or characters), and **entity accuracy**: the share of annotated phone numbers, pincodes, amounts, names, cities and power companies that appear in the text, overall and per kind. |
| **Latency** | p50 and p95 of the time to final and of the time to first partial, and the share of turns inside the budget below. |
| **Independence** | Whether the listener needs an outside service (`evals/scoreboard/engines.json`). |

## Run it

```bash
python -m voice_agent.evals.scoreboard \
  --reference evals/scoreboard/local/reference.jsonl \
  --results   evals/scoreboard/local/suno.jsonl evals/scoreboard/local/whisper.jsonl evals/scoreboard/local/sarvam.jsonl \
  --out-md    evals/scoreboard/local/results.md
```

It needs no network and no key. Every listener must have a result for every reference turn; a missing turn is an error, never a better score. A listener that is not in `engines.json` is also an error, because its independence would be unknown.

**Try it on the fixture** (four synthetic turns, made up to exercise the code; the numbers mean nothing about any real listener):

```bash
python -m voice_agent.evals.scoreboard --reference tests/fixtures/scoreboard/reference.jsonl \
  --results tests/fixtures/scoreboard/suno.jsonl tests/fixtures/scoreboard/sarvam.jsonl
```

## Files

**Reference** (`reference.jsonl`), one turn per line:

```json
{"id": "t1", "reference": "what was actually said, corrected by a person", "entities": {"phone": "9876543210", "city": ["पुणे", "Pune"], "amount": "3000"}}
```

Digit kinds (`phone`, `pincode`, `amount`, `number`) are matched on the digits only, so a listener has to write `3000`, not "तीन हज़ार". Every other kind is matched on the letters, ignoring spaces, punctuation and the nukta; give a list when several spellings are right. Spelling differences such as पुणे and पूणे are **not** forgiven, so use a corrected reference.

**Results**, one file per listener, one turn per line, in the format `scripts/suno_transcribe.py` already writes:

```json
{"id": "t1", "engine": "suno", "text": "...", "ms": 320, "first_partial_ms": 410}
```

`ms` is the listener's time for the turn. `first_partial_ms` is optional and needs a streaming run. Suno and Whisper results come from `scripts/suno_transcribe.py --engine indic|whisper` on a manifest of the same turns. The current third-party listener (Sarvam) comes from `python -m voice_agent.evals.sarvam_runner --manifest turns.jsonl --out sarvam.jsonl`, which reads the same manifest and sends each turn through the call the agent itself makes. It needs `SARVAM_API_KEY`, sends the audio to Sarvam and costs Sarvam's rate, so use it only on audio you may send there. `--dry-run` prints the minutes and the estimated cost and sends nothing. A real run requires `--max-inr` and is refused before any request if the estimate is over it. The estimate uses Rs 0.59 per minute, the dearer of the repo's two figures; the plain-request price itself is not checked. Its `ms` is one request's time, network included, so it is **not comparable** with the streaming listener's time to final, and it has no first-partial number (the column shows n/a). It is tested against a fake client and has **not yet been run against the real API**.

## The test set

The set is real telephone audio with corrected transcripts, built from the reviewed and gold-labelled calls. **It stays on your machine.** Real audio and transcripts must never be committed: keep them in `evals/scoreboard/local/`, which is git-ignored, and only with consent and masked personal data (see `src/voice_agent/ingest/`). Only the code, the fixture and the results table go in the repo, and the table carries numbers, not audio or text.

## Latency budget (DRAFT)

Stored in `evals/scoreboard/budget.json`. **These numbers are a proposal, not a decision**: they come from what the code measures today and need confirming before Phase 0 closes.

| | Budget at p95 | Why |
|---|---|---|
| Time to final | 700 ms | The engine's own time for a turn. The 500 ms end-of-speech wait (`STT_SILENCE_MS`) is the same for every listener and is not counted, so a turn is handed to the controller about 1.2 s after the customer stops. |
| Time to first partial | 800 ms | From the start of speech. Partials drive early parsing and barge-in. |

A listener can win on error rate and still fail the budget. Per the roadmap, the budget is a hard limit.

## Results

No real results are committed yet. The first run on the real test set will go here, as the output of `--out-md`.

## What is left for the Phase 0 gate

- Build the real test set locally and run Suno, Whisper and the current third-party listener over it.
- Run the Sarvam runner once on the real set (it is only tested against a fake client), and decide how to compare its latency fairly: a streaming run would give it a real first-partial number.
- Confirm or change the latency budget, then commit the first results table.
