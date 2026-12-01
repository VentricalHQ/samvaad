# Samvaad: the vision

This is where Samvaad is going. It is a direction, not a promise: each part below becomes real only when it passes its tests. Where it describes something that does not exist yet, it says so.

## In one sentence

**You tell Samvaad who it is and what it should know, and it holds the call.** For example: "You are a sales caller for a rooftop-solar installer." Samvaad finds the knowledge it needs, speaks and listens in the caller's language, answers what it is asked, and gets better from the calls it makes, with people approving what it learns.

Today Samvaad follows an approved script, and models only help understand, choose and reword. The vision is that the **agent** is the starting point, and the script becomes optional.

## What a person gives Samvaad

An **agent profile**, kept as files and versioned, so a company or a project is a setting and not code:

| Part | What it is |
|---|---|
| **Instruction** | Who the agent is, the goal of the call, how to open it, the tone. Written in plain language. |
| **Knowledge** | What the agent may state as fact: built from a public website or documents, reviewed by a person. |
| **Voice and language** | Which languages, which voice. Hindi and English first, with Hinglish switching between them. |
| **Guardrails** | The rules that are never up to a model (below). |

SolarSquare-style solar sales is the first profile. The engine should not know that company's name.

## How a turn works

```
Customer speaks → Listen → Understand → Policy → Converse → Speak → Customer hears
                   Suno     Samjho      rules     Likho      Bolo
                                        in code      ▲
                                                  Knowledge
                                                (looked up, with sources)
```

- **Listen (Suno):** speech to text, streaming.
- **Understand (Samjho):** what the customer meant. It routes the call and feeds analytics.
- **Policy (code):** the rules that are not up to a model.
- **Converse (Likho):** the conversation model. It follows the instruction, keeps the call's memory, and answers, using facts looked up from the knowledge.
- **Speak (Bolo):** text to speech.

Chuno, which picks among scripted lines, matters in script mode and much less in agent mode.

## Three modes, one engine

| Mode | Who decides what is said |
|---|---|
| `script` | The controller, from the approved script. Models only help (today's default). |
| `natural` | The controller picks the move, and a model words it. |
| `agent` | The instruction-led agent converses. The policy layer still enforces the rules. |

All three live in the same engine and the same call path. Moving to `agent` is a new **version** of the engine and of Likho, not a rewrite.

## Knowledge

Facts and behaviour are taught in different ways.

- **Facts are looked up, not trained in.** Prices, subsidies and warranty terms change, and a model trained on them forgets or invents them. At answer time the agent retrieves approved entries and answers from them, and each entry keeps its source.
- **Behaviour is trained.** How to open a call, handle an objection, stay natural: this is what fine-tuning is for.

Building a knowledge base from a public website:

1. **Crawl** the site, respecting its terms and robots rules.
2. **Extract** candidate facts, each with its source URL and the date it was read.
3. **Review.** A person approves, edits or rejects each one. Nothing unreviewed may be stated as fact. Conflicts between sources are flagged and left unspoken until resolved.
4. **Version and refresh.** Re-read on a schedule and show what changed.

**When the knowledge has no answer, the agent says an expert will follow up. It never invents one.** This single behaviour matters most for trust.

## Learning, with people in the loop

```
calls → corrections → approval → periodic training → test against the current version → promotion
```

- Corrections come from the Labs "save and correct" step: the true transcript, the right reading, the better reply.
- A model **never promotes itself**. Each new version has to beat the current one on a fixed test set, kept apart from the training data, before a person promotes it.
- Customer audio is used for training only with consent and masking.

## Rules that stay in code

A model does not decide these, in any mode:

- stop calling when asked (do-not-call)
- say it is an AI when asked, and never claim to be a person
- the recording notice at the start
- no prices, savings or outcome promises that are not in approved knowledge
- clean endings and callbacks
- the booking and the lead record

## Principles

- **Rules in code, not in the prompt.**
- **Measure before building.** Every change is judged on the same fixed test set (the [scoreboard](scoreboard.md)).
- **Fall back, do not improvise.** A failed check, a slow model or a missing fact ends in a safe answer.
- **Hindi and English first**, then the other Indian languages, one language at a time, each passing its own tests.
- **Open by default.** The engine, the console and the tools are open. A company's knowledge and call data are not.

## Not goals

- A model that decides its own rules, or promotes its own training.
- Stating scraped facts nobody reviewed.
- Quoting prices or promising outcomes from a model's memory.
- Hard-coding any one company into the engine.

## How the work is organised

| Ticket | What | State |
|---|---|---|
| **ITT-109** | Labs: Pipeline, Listen, Understand, Choose, Write | Built and merged. Save-and-correct, the Train panel and the Speak lab are still to do |
| **ITT-110** | Hindi and English first, then more languages | Planned |
| **ITT-111** | Bolo: Samvaad's own voice | In progress: choosing the model, nothing in the repo yet |
| **ITT-112** | The instruction-led engine, the knowledge base and the learning loop | Planned (this document) |

Phases for ITT-112:

- **A. Instruction-led mode.** An `agent` mode with a hosted language model, a short fact sheet in the prompt and the policy layer, tested in the Labs Pipeline tab.
- **B. Knowledge ingestion.** From a website into a reviewable knowledge base, as a tab in Dataset.
- **C. Grounded answers.** Retrieval with sources, and the "I do not know" behaviour.
- **D. The learning loop.** Save-and-correct, approval, training and promotion gates.
- **E. Samvaad's own conversation model.** A new Likho version on a stronger base model, trained on dialogue.

## Versioning

Parts are versioned separately, and a release number is computed from them. The engine (the software) and the model bundle are versioned separately. Adding `agent` mode is a MINOR release of the engine. The bundle changes only when a model does: a new Likho with the same contract is a MINOR bump of the bundle. A different kind of Likho would be a MAJOR one.

## Open questions

- Which language model to start with: a hosted one (Sarvam) now, and an own model later?
- What response time the call needs, and what that allows (a call needs the reply to start in 1 to 2 seconds).
- Where customer data and training data live, and which consent rules apply.
- What the first test set for `agent` mode should contain.
