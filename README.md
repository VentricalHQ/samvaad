<div align="center">

<img src="docs/assets/logo.svg" alt="Samvaad logo" width="120" height="120" />

# Samvaad

**संवाद · An open voice agent for natural conversations in Hindi and Hinglish**

*It listens, understands, follows a script you can read, and never says what it isn't allowed to say.*

<br/>

![Models](https://img.shields.io/badge/samvaad%20models-2.4.0-0B6B66?style=flat-square)
![Engine](https://img.shields.io/badge/engine-2.5.0-1F8A84?style=flat-square)
![License](https://img.shields.io/badge/license-Apache%202.0-blue?style=flat-square)
![Python](https://img.shields.io/badge/python-3.11%2B-3776AB?style=flat-square&logo=python&logoColor=white)
![Node](https://img.shields.io/badge/node-18%2B-5FA04E?style=flat-square&logo=node.js&logoColor=white)
![Language](https://img.shields.io/badge/language-Hindi%20%C2%B7%20Hinglish-FF9933?style=flat-square)
![Status](https://img.shields.io/badge/status-pre--release-lightgrey?style=flat-square)

[Overview](#overview) · [Versions](#-versions-and-components) · [How it works](#%EF%B8%8F-how-it-works) · [Quick start](#-quick-start) · [Configuration](#%EF%B8%8F-configuration) · [Contributing](#-contributing) · [License](#-license)

</div>

<br/>

## Overview

Samvaad (संवाद, "dialogue") is a voice agent that makes phone-style conversations in **Hindi and code-mixed Hinglish**. It was built to qualify leads for a solar installer: it greets the customer, asks the questions on a script, handles objections, and books a visit. The same engine can run any script-driven call.

Most voice bots hand the whole conversation to a language model and hope. Samvaad doesn't. **The LLM only helps *understand* what the customer said. The decisions about what to say next are plain code.** That makes the agent predictable, testable and auditable.

---

## ✨ What makes it different

| | |
|---|---|
| 🧭 **Rules in code, not in the prompt** | Call flow, qualification gates and "never say this" rules are deterministic Python. The model cannot talk its way past them. |
| 🗣️ **Approved lines, natural delivery** | The agent speaks from a library of pre-written, pre-generated lines in your script. Live speech is only used where a line needs the customer's name or a slot. |
| ⚡ **Built for turn-taking** | Streaming speech-to-text drives speech start/end events, so the agent stops when interrupted and answers fast. |
| 🧠 **Fast path first** | Cheap deterministic parsers handle clear answers ("तीन हज़ार", "haan") before the LLM is ever called. |
| 🙋 **Honest by design** | Says the call is recorded, admits it is an AI if asked, never quotes prices or promises, and stops immediately on "call mat karo". |
| 🎛️ **Operator console** | A browser console to run and watch calls, edit the script, review transcripts, correct mistakes and manage versions. |
| 🧪 **Testable without a phone** | A text simulator and scripted personas let you run whole conversations in tests, with no audio and no network. |
| 📦 **Every call is a record** | Each call produces a structured lead record, a transcript, a stereo recording (customer left, agent right) and a score. |

---

## 📦 Versions and components

### Latest model release: Samvaad `2.4.0`

The models are released as one bundle with one version, even though it has three parts inside. The engine that runs them is versioned separately (below), so the two numbers can differ. The bundle version is computed from the previous bundle: MAJOR if a part's major changed, MINOR if a part's minor changed, otherwise PATCH.

| Part of the 2.4.0 bundle | What it does | Version |
|---|---|---|
| **Samvaad Likho** (writer) | Writes the words of a reply within the controller's decision; a LoRA fine-tune of Qwen3-1.7B, behind a per-call toggle | `0.4.0` |
| **Samvaad Chuno** (chooses) | Picks the best approved line among the candidates the controller offers | `1.1.0` |
| **Samvaad Samjho** (understands) | Reads what the customer meant, in the controller's own vocabulary (answer, objection, callback, do-not-call, and so on) | `2.3.0` |

### Voice components

| Component | What it does | Status | Version |
|---|---|---|---|
| **Samvaad Suno** (listens) | Local speech-to-text: IndicConformer Hindi CTC on CPU, with its own endpointing, partials, text clean-up and a confidence per final. The customer's audio never leaves the machine. Sarvam STT remains the default listener | experimental | `0.2.0` |
| **Samvaad Bolo** (speaks) | Own text-to-speech voice, to match Suno on the speaking side | planned | n/a |

### Everything else in the repo

The engine and the console carry their own version, separate from the models' bundle. Scripts are versioned on their own, because a script can change without the engine changing.

| Component | What it is | Version | Where |
|---|---|---|---|
| **Agent engine** | The whole application: call controller, the instruction-led agent, parsers, speech and NLU layers, FastAPI server | `2.5.0` | [`src/voice_agent/`](src/voice_agent) |
| **Operator console** | React + Vite web app to run calls, edit scripts, review and correct, and the Labs | `2.5.0` | [`console/`](console) |
| **Script: SOP family** | Approved lines, questions and objection answers that follow the sales SOP gate order | `12.2.1` | [`content/v9/`](content/v9) |
| **Script: own family** | The shorter, conversation-first script from top-performing calls; still captures every SOP field | `10.6.1` | [`content/v10_own/`](content/v10_own) |
| **Earlier scripts** | Kept so past calls can be replayed against the script they used | `1.0.1` to `8.0.0` | [`content/`](content) `v1/` to `v8/` |
| **Simulator** | Customer simulators and scripted personas for whole-call tests | n/a | [`sim/`](src/voice_agent/sim), [`tests/personas/`](tests/personas) |
| **Deployment** | Dockerfile and Kubernetes manifests (kind, EKS) | n/a | [`deploy/`](deploy) |

Trained model files are not stored in this repository. `python -m voice_agent.train.registry bundle list` shows every trained bundle on your machine. Licences of the open models Samvaad builds on are in [`THIRD_PARTY_NOTICES.md`](THIRD_PARTY_NOTICES.md).

**Built on:** [Sarvam AI](https://www.sarvam.ai/) (speech-to-text, text-to-speech, LLM, voice cloning) · [FastAPI](https://fastapi.tiangolo.com/) · [scikit-learn](https://scikit-learn.org/) · [React](https://react.dev/) · [Vite](https://vitejs.dev/) · PostgreSQL (optional, for the call corpus).

---

## 🏗️ How it works

```
 Customer ──audio──▶ Browser console ──16 kHz PCM / WebSocket──▶ Backend (FastAPI)
                                                                     │
                       ┌─────────────────────────────────────────────┤
                       ▼                                             │
              Streaming STT (hi-IN)                                  │
            speech start / end, transcript                           │
                       │                                             │
                       ▼                                             │
          1. Deterministic parsers  ── confident? ──┐                │
          2. LLM interpreter (JSON only) ◀──────────┘ if not         │
                       │                                             │
                       ▼                                             │
           Call controller  (SOP gates in code)                      │
           decides which approved line to speak                      │
                       │                                             │
                       ▼                                             │
        Pre-generated line audio  /  live TTS for names & slots ─────┘
                       │
                       ▼
        Events pushed to the console over SSE; call saved to disk
        (record.json · transcript · recording.wav · score)
```

1. The **console** (in the browser) captures the mic and plays the agent. No audio devices are needed on the server, so it runs fine in a container.
2. **Real-time STT** gives speech start/end events and transcripts. They drive turn-taking and barge-in.
3. Each customer turn goes to **deterministic parsers**; if they aren't confident, to the **LLM interpreter**, which returns JSON only.
4. The **call controller** applies the script's gates in code and picks which approved line to speak.
5. Lines are **pre-generated audio**; live TTS covers acknowledgements and lines that contain the customer's name or a slot value.

Speech and language services currently come from [Sarvam AI](https://www.sarvam.ai/) (STT, TTS, LLM, voice cloning). The speech and NLU layers are separate modules so other providers can be swapped in.

---

## 🚀 Quick start

You need **Python 3.11+** and, for the console, **Node 18+**.

```bash
git clone <this-repo> samvaad && cd samvaad

# Python
python -m venv .venv
.venv/bin/pip install -e '.[dev]'
cp .env.example .env            # add your SARVAM_API_KEY

# Run the tests (no network, no key needed)
.venv/bin/pytest -m 'not live'
```

### Try a conversation without any audio

Type the customer's lines and watch the real controller work:

```bash
.venv/bin/python -m voice_agent.textsim --name Pankaj             # parsers + the LLM
.venv/bin/python -m voice_agent.textsim --name Pankaj --offline   # parsers only, no key or network
```

Scripted customers live in [`tests/personas/`](tests/personas) and run as tests.

### Run the console

```bash
.venv/bin/python -m voice_agent                # API + SSE on http://localhost:8765
cd console && npm install && npm run dev       # Vite dev server, /api proxied to :8765
```

For a single process, run `npm run build` inside `console/` and open <http://localhost:8765>. To look at a saved call without calling anyone:

```bash
.venv/bin/python -m voice_agent --replay data/calls/<id>/record.json
```

To connect a real phone line, see [`docs/operator-setup.md`](docs/operator-setup.md).

### Give it its voice

```bash
# 1. Smoke test: TTS to a file, an LLM call, and latency numbers
.venv/bin/python scripts/smoke_sarvam.py

# 2. Pre-generate the lines you name (always name them: --all costs money)
.venv/bin/python scripts/generate_lines.py --only ask_bill,faq_visit_free

# 3. Optional: clone a voice from a clean 15 s clip (with the speaker's consent)
.venv/bin/python scripts/clone_voice.py clip.wav --name <name>
```

---

## ⚙️ Configuration

Everything is set in `.env` (never committed).

| Variable | What it does |
|---|---|
| `SARVAM_API_KEY` | **Required.** Speech and language services. |
| `AGENT_NAME` | The name the agent gives itself. Default `Pari`. |
| `TTS_SPEAKER` / `VOICE_ID` | Built-in voice, or a cloned voice id (wins when set). |
| `STT_SILENCE_MS` | Silence that ends the customer's turn. Default `500`. |
| `STT_VAD_THRESHOLD` | Speech-detection strictness, `0.0–1.0`. Default `0.6`. |
| `STT_MIN_SPEECH_MS` | Shortest sound that counts as speech. Default `250`. |
| `NO_INPUT_TIMEOUT_S` | Silence before a re-prompt. A second silence ends the call as a callback. Default `8`. |
| `BACKCHANNEL` | `off` (default) or `on`. Experimental soft acknowledgements while the customer talks. |
| `MODE` | `bridge` (phone line through virtual audio devices) or `local` (laptop mic). |
| `DATA_DIR` | Where calls are saved. Default `data`. |
| `CONTENT_DIR` | Where the script YAML lives. Default `content/`. |
| `ASSETS_DIR` | Where pre-generated line audio lives. |
| `HOST` / `PORT` | Bind address and port. Default `127.0.0.1:8765`. |

See [`.env.example`](.env.example) for the full list.

---

## 📜 The script is data

The agent's behaviour lives in YAML under [`content/`](content), not in code you have to edit:

- `lead_qualification.yaml`: the approved lines, their tones, and the FAQ answers
- `questions.yaml` and `objections.yaml`: what to ask and how to answer pushback
- `fact_sheet.yaml`: the facts the agent is allowed to state
- `stt_vocabulary.yaml`: domain terms passed to speech recognition
- `personas/`: the agent's name and voice settings
- `v1/ … v10_own/`: earlier script versions, kept so calls can be replayed against them

The console's **Script** page edits these with versioning, so a change never silently rewrites history.

---

## 🧰 What's in the repo

```
src/voice_agent/
  audio/    browser audio over WebSocket, call recorder
  speech/   real-time STT, TTS, voice cloning, audio cache
  nlu/      deterministic parsers, LLM interpreter
  flow/     the rules (gates) and the call controller
  app/      FastAPI server, SSE, replay, console API
  train/    training and evaluation of the reply models
  sim/      customer simulators for whole-call tests
  ...       scoring, scorecards, script store, corrections
console/    React + Vite operator console
content/    the script: lines, questions, objections, personas
evals/      evaluation sets and simulated personas
scripts/    smoke test, line generation, voice cloning, audits
deploy/     Kubernetes manifests (kind / EKS) and local helpers
tests/      unit tests and scripted-call personas
docs/       design notes and specs
```

Deployment notes are in [`deploy/README.md`](deploy/README.md).

---

## 💸 Cost

A call costs roughly **₹2–3** with the default setup. The console shows a running estimate per call, and it is saved as `cost_inr` in the call record. The estimate adds streamed STT audio, live TTS characters and LLM tokens. Pre-generated lines cost nothing at call time.

---

## 🔒 Responsible use

Samvaad makes calls that sound human. Please use it that way on purpose:

- **Tell people it's an AI** when they ask, and say the call is recorded.
- **Honour "stop" at once.** The do-not-call path is built in; keep it.
- **Get consent** before cloning anyone's voice.
- **Use test numbers** while developing. Never replay real customers' calls without masking personal data (see `ingest/`).
- Follow the telemarketing and recording laws where you operate.

---

## 🤝 Contributing

Issues and pull requests are welcome. Good places to start: new languages and providers behind the `speech/` and `nlu/` interfaces, more scripted personas in `tests/personas/`, and docs.

Where the project is going is in the [vision](docs/vision.md), and what each phase needs is in the [roadmap](docs/roadmap.md).

Before opening a PR, run `pytest -m 'not live'` and `cd console && npm test`.

## 📄 License

Samvaad is released under the [Apache License 2.0](LICENSE).

You may use, modify and distribute it, including commercially, **as long as you give credit**:

- keep the copyright notice and the [`NOTICE`](NOTICE) file with any copy or derivative you distribute,
- state significant changes you made to the files,
- include a copy of the license.

The license also grants a patent license from contributors, and it does **not** grant the right to use the Samvaad name or logo to endorse your product.

## 🙏 Citing and crediting

If you build on Samvaad, please link back to this repository in your README or about page, for example: *"Built with [Samvaad](https://github.com/VentricalHQ/samvaad)."*
