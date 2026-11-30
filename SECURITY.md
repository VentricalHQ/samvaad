# Security Policy

## Supported versions

Security fixes go to the latest released version of Samvaad. Older releases are not patched.

| Version | Supported |
|---|---|
| 2.4.x | Yes |
| < 2.4 | No |

## Reporting a vulnerability

Please **do not open a public issue** for a security problem.

Report it privately through GitHub: open the **Security** tab of this repository and choose **Report a vulnerability** (a private security advisory). Include:

- what you found and where (file, endpoint or component),
- steps to reproduce, or a proof of concept,
- the version or commit you tested,
- the impact as you understand it.

You can expect an acknowledgement within 5 working days and a status update within 14 days. We will credit you in the release notes unless you prefer to stay anonymous.

## Scope

In scope: the agent engine (`src/voice_agent/`), the operator console (`console/`), the Docker and Kubernetes files (`deploy/`), and the scripts in `scripts/`.

Particularly interesting: ways to bypass the do-not-call path or the "never say this" rules, leaks of call audio, transcripts or lead data, and unauthenticated access to the console API.

Out of scope: vulnerabilities in third-party services (Sarvam, Postgres, MongoDB) or in the open models listed in `THIRD_PARTY_NOTICES.md`; report those upstream.

## Handling secrets and personal data

Never include API keys, real customer call recordings, or personal data in an issue, pull request or advisory. Mask personal data before sharing any call (see `ingest/`).
