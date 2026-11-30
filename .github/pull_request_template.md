## What changed and why

<!-- Short description. Link the issue it closes, if any: Closes #123 -->

## Part of Samvaad touched

- [ ] Agent engine (`src/voice_agent/`)
- [ ] Operator console (`console/`)
- [ ] Script / line library (`content/`) — bumped `script_version` and changelog
- [ ] Simulator / personas
- [ ] Deploy / Docker
- [ ] Docs only

## Checklist

- [ ] `pytest -m 'not live'` passes
- [ ] `cd console && npm test && npm run build` passes (if the console changed)
- [ ] Added or updated tests
- [ ] No real call data, personal data, keys or `.env` files included
- [ ] Safety behavior is unchanged (recording notice, AI disclosure, no prices or promises, do-not-call)
