# Changelog

All notable changes to Samvaad are recorded here. The format follows [Keep a Changelog](https://keepachangelog.com/en/1.1.0/). Samvaad's models are released as one bundle with one version; the parts inside it are versioned separately (see below). The engine (the software that runs the models) and the console carry their own version, which can run ahead of the bundle's. Scripts under `content/` carry their own versions and changelogs.

## [Unreleased]

## [2.5.0] - 2026-12-01 (engine and console; not yet tagged)

The models are unchanged, so the Samvaad bundle stays at 2.4.0. This is a release of the engine and the console.

### Added

- **Labs** in the console: a Pipeline tab that shows every stage of one customer line (listen, understand, decide, choose, write, speak) with timing and the running call, and one tab per component: Listen (record or upload, with words shown live), Understand (Samjho), Choose (Chuno) and Write (Likho). Labs only read and run: nothing is saved.
- **Instruction-led mode (experimental)** in the Pipeline tab: the agent follows a written instruction and answers from approved facts, with no script. The rules stay in code: do-not-call, saying it is an AI, the recording notice, checks on every reply, and qualification decided by the existing gate rules. The language model is Sarvam's for now, so each turn costs money and a Labs call is capped.
- **Instruction-led calls (experimental):** a real call can run in `agent` mode. The agent follows a written instruction and answers from approved facts, with no script. It listens with Suno only (if Suno is not running the call does not start; it never falls back to Sarvam's listener) and its words appear in the live transcript as text: no text-to-speech is used anywhere in the call, and a stand-in refuses every attempt. A small voice interface is where Samvaad Bolo will plug in. The call writes its normal record: the outcome is mapped from what the agent learned and the existing gate rules, and the language model's cost is added to the call's cost. The Call page has a Mode choice and an instruction box.
- `docs/vision.md`.

- Repository health files: `SECURITY.md`, `CONTRIBUTING.md`, `CODE_OF_CONDUCT.md`, `CODEOWNERS`, issue and pull request templates.
- Automation: Dependabot configuration, a CI workflow (Python tests, console tests and build, Docker build) and a CodeQL workflow.
- Phase 0 scoreboard: `python -m voice_agent.evals.scoreboard` scores each listener on the same fixed turns for error rate (WER, CER, entity accuracy), latency against a draft budget, and independence. See `docs/scoreboard.md`.
- `python -m voice_agent.evals.sarvam_runner` writes the scoreboard's results file for the current Sarvam listener (tested against a fake client).
- `docs/roadmap.md`.

### Changed

- Engine and console versions set to 2.5.0. The Samvaad bundle stays at 2.4.0: it holds the models, and none changed.
- Regenerated `uv.lock`. It was out of date and was missing `openpyxl` and `pymongo` (and their dependencies `et-xmlfile` and `dnspython`), which `pyproject.toml` already declares.
- `pytest` puts the repo root on its path, so `tests.*` imports resolve with plain `pytest` (one test file could not be imported before).

### Fixed

- A call's speculative speech tasks are now awaited when the call shuts down, so none outlives it (a test that checked this was flaky on slow machines).

## [2.4.0]

First public release.

### Added

- **Agent engine**: call controller, deterministic parsers, speech and NLU layers, and a FastAPI server. Decisions about what to say next are plain code; the LLM only helps understand the customer.
- **Operator console**: React + Vite web app to run and watch calls, edit scripts, review transcripts, correct mistakes and manage versions.
- **Script library**: SOP family `12.2.1` (`content/v9/`), own family `10.6.1` (`content/v10_own/`), and earlier scripts `1.0.1` to `8.0.0` kept so past calls can be replayed.
- **Simulator**: customer simulators and scripted personas for whole-call tests with no audio and no network.
- **Deployment**: Dockerfile and Kubernetes manifests (kind, EKS).
- Apache-2.0 license, `NOTICE` and `THIRD_PARTY_NOTICES.md`.

### Parts of the 2.4.0 bundle

| Part | Version |
|---|---|
| Samvaad Likho (writer) | 0.4.0 |
| Samvaad Chuno (chooses) | 1.1.0 |
| Samvaad Samjho (understands) | 2.3.0 |
| Samvaad Suno (listens, experimental) | 0.2.0 |

### Changed

- Engine and console versions set to 2.4.0 to match the release.
- The product name is spelled Samvaad throughout code comments, messages, tests, scripts and deploy files. Identifiers, environment variables, API fields and the applied migration are unchanged.

[Unreleased]: https://github.com/VentricalHQ/samvaad/compare/engine-v2.5.0...HEAD
[2.5.0]: https://github.com/VentricalHQ/samvaad/compare/v2.4.0...engine-v2.5.0
[2.4.0]: https://github.com/VentricalHQ/samvaad/releases/tag/v2.4.0
