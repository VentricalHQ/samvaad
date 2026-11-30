"""Per-call turn-taking choices (Track B): how long the customer must be silent before the speech recogniser calls the turn over.

500 ms is the proven default. 400 ms is an experiment Ashwin can A/B on test calls: it answers sooner but may cut off a customer who pauses
mid-sentence. The choice goes through GET /api/call/options and the call-start request (stt_silence_ms) and is recorded on the call."""
import dataclasses

SILENCE_CHOICES = (500, 400)


def options_provider(settings):
    """(provider, check) for CallOptions.add: the silence choices, and a reason when a call asks for one that is not offered."""
    default = settings.stt_silence_ms

    def provider() -> dict:
        return {"stt_silence_options": [{"ms": ms, "is_default": ms == default} for ms in dict.fromkeys((*SILENCE_CHOICES, default))],
                "default_stt_silence_ms": default}

    def check(chosen: dict) -> str | None:
        ms = chosen.get("stt_silence_ms")
        if ms is None or ms == default or ms in SILENCE_CHOICES:
            return None
        return f"stt_silence_ms must be one of {sorted({*SILENCE_CHOICES, default})}, not {ms!r}"

    return provider, check


def call_settings(settings, stt_silence_ms: int | None):
    """The settings one call runs with: a copy with its own silence value (the shared settings are never changed)."""
    if stt_silence_ms is None or stt_silence_ms == settings.stt_silence_ms:
        return settings
    return dataclasses.replace(settings, stt_silence_ms=stt_silence_ms)
