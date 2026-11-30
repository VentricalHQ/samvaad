# Contributing to Samvaad

Thanks for helping. Issues and pull requests are welcome. By taking part you agree to follow the [Code of Conduct](CODE_OF_CONDUCT.md). Report security problems privately, as described in [SECURITY.md](SECURITY.md).

## Good places to start

- New languages and providers behind the `speech/` and `nlu/` interfaces
- More scripted personas in `tests/personas/`
- Documentation

For anything large, open an issue first so we can agree on the approach.

## Setup

You need Python 3.11+ and, for the console, Node 18+.

```bash
python -m venv .venv
.venv/bin/pip install -e '.[dev]'
cd console && npm ci
```

The [README](README.md) has the full quick start, including the text simulator that runs whole conversations with no audio or network.

## Before you open a PR

```bash
.venv/bin/pytest -m 'not live'      # no network, no API key needed
cd console && npm test && npm run build
```

CI runs the same checks. Tests marked `live` call real Sarvam services and are never run in CI.

## Ground rules for changes

- **Rules stay in code.** The LLM helps understand the customer; decisions about what to say are deterministic Python. Don't move gates or "never say this" rules into a prompt.
- **Keep the safety behavior.** Saying the call is recorded, admitting to being an AI when asked, never quoting prices or promises, and stopping at "call mat karo" must keep working.
- **Add a test** for behavior you add or fix. A scripted persona in `tests/personas/` is a good fit for call-flow changes.
- **Scripts are versioned on their own.** If you change a line library under `content/`, bump its `script_version` and add a changelog entry.
- **No personal data.** Never commit real call recordings, transcripts or customer details, and never commit `.env` or keys.
- **Don't edit applied migrations.** Add a new file under `src/voice_agent/db/migrations/`.
- Keep pull requests focused, and describe what changed and why.

## Commits

Write a short imperative subject line ("Fix endpointing on short replies"). Add a body when the reason isn't obvious.

## Licensing

Samvaad is under the [Apache License 2.0](LICENSE). Contributions are accepted under the same license, and the [NOTICE](NOTICE) file must be kept with any copy you distribute.
