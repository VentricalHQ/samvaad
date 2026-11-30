# Samvaad roadmap

Where Samvaad is going, and the order we plan to get there. It is a plan, not a promise: phases are ordered by dependency, not by date, and each one has a gate that has to be met before the next begins.

## Where we are

Samvaad is a cascade: **Suno** listens, **Samjho** and **Chuno** decide, **Likho** writes, and the controller keeps the rules. Speaking still uses a third-party voice. **Bolo**, our own voice, is planned.

| Component | Role | Version | Status |
|---|---|---|---|
| Samvaad Suno | Listens (speech to text) | 0.2.0 | experimental |
| Samvaad Samjho | Understands (intent) | 2.3.0 | in the 2.4.0 bundle |
| Samvaad Chuno | Chooses the reply line | 1.1.0 | in the 2.4.0 bundle |
| Samvaad Likho | Writes the reply | 0.4.0 | in the 2.4.0 bundle |
| Samvaad Bolo | Speaks (text to speech) | n/a | planned |

## Goals

We want three things, and they pull against each other:

1. **Lower error rate.** Hear Hindi and Hinglish on a real phone line correctly, especially numbers, names, cities and amounts.
2. **Lower latency.** Reply fast enough that the call feels like a conversation.
3. **Independence.** Run the whole stack on our own models, with no required third-party speech or language service.

Lower error rate is what makes independence safe. Latency has to stay inside a fixed budget so that gains in accuracy do not slow the call down. A wrong phone number or amount is worse than a slow reply.

## Principles

- **Measure before building.** Every change is judged on the same fixed test set.
- **Rules in code, not in the prompt.** The controller keeps authority over the call flow, the gates and the "never say" rules, whatever model sits below it.
- **Fall back, don't improvise.** If a model is unsure, the call falls back to an approved line or a safer path.
- **Privacy first.** Customer audio is used for training only with consent and masking.

## Phase 0: the scoreboard

Build the way we measure before we change anything.

- A fixed test set of real telephone audio with corrected transcripts, built from the reviewed and gold-labelled calls.
- Three numbers for every candidate, run side by side (Suno, Whisper and the current third-party listener):
  - **Error rate:** word and character error rate, plus entity accuracy for phone numbers, names, cities, power companies and amounts.
  - **Latency:** time to first partial and time to final, per turn, against a per-turn budget we set here.
  - **Independence:** whether the candidate needs an outside service to work.
- An evaluation script anyone can run, with a results table committed to the repo.

**Gate:** one command reproduces the scoreboard, and the latency budget is written down.

## Phase 1: fewer errors without retraining

Low-cost fixes to Suno, measured on the Phase 0 set.

- **Domain biasing.** Boost solar and utility vocabulary, and lists of cities and power companies, built from the fact sheet and script.
- **Normalisation.** Better handling of numbers, names, addresses and amounts, including English digit words written in Devanagari.
- **Long turns.** Replace the current 8-second partial window with a rolling window so long answers are not cut.

**Gate:** entity accuracy closes a meaningful share of the gap to the current third-party listener.

## Phase 2: hybrid mode

The first step toward independence.

- Calibrate Suno's confidence per final.
- When confidence is high, use Suno alone. When it is low, or a key field looks wrong, fall back to the third-party listener for that turn, and ask the customer to repeat for critical fields.
- Track the fallback rate. Each point it falls is a point of outside usage removed.

**Gate:** error rate at or below the third-party listener on the Phase 0 set, with the fallback rate going down over time.

## Phase 3: a better model

- Fine-tune the base speech model on corrected calls, with telephone-codec, noise and speaking-rate augmentation. Only with consent and masked audio.
- Try the streaming (RNNT) head to cut the delay before the first partial, and quantise to INT8 for speed.
- Check that Suno runs alongside Likho on the same machine without slowing a long call.

**Gate:** Suno beats the third-party listener on the Phase 0 set, and latency stays inside the budget.

## Phase 4: running without a third-party listener

- Turn the fallback off once error rate has stayed at or below the third-party listener, with room to spare, across weeks of real calls.
- Ship Suno as the default listener.

**Gate:** fallback disabled for at least one release with no regression on the scoreboard.

## After that

- **Bolo (own text to speech).** Completes Suno → Likho → Bolo, so the whole voice stack is ours.
- **Retrieval for company knowledge.** Retrieve from approved, versioned content (FAQ, objection answers) so Likho can answer more questions without a new script line each time. Keep the controller's checks after the writer, and fall back to the approved line when nothing is found.
- **Toward speech-to-speech.** Move in stages: first an audio-aware model that reads speech and writes text, keeping Bolo for the voice; then a full speech-to-speech model distilled from the cascade. The controller stays in charge, and the new model runs in shadow mode first, proposing replies that the controller checks.
- **Call data.** Log every turn as aligned audio, text, intent, state and reply, with consent and masking. This is the training data speech-to-speech needs.

## Risks

- **Little open Hindi/Hinglish speech data.** Our own call data is the main advantage, which makes consent and masking essential.
- **Accuracy against latency.** Larger models cost time. The latency budget from Phase 0 is a hard limit.
- **Real-time speech-to-speech is hard** to run on modest hardware.
- **Independence against safety.** Keep the fallback and the "ask to repeat" path until the data shows they can go.

## Not planned

- Replacing the controller with a model that decides the call flow on its own.
- Quoting prices, savings or promises from a model. The "never say" rules stay in code.

## Contributing

Help is welcome at every phase, especially Phase 0 (evaluation sets and scripts), Hindi and Hinglish text normalisation, and new scripted test personas. See the issue tracker for open work.
