"""Experimental speed for Likho (TECH-91): per-call switches, all OFF by default (samvad_writer.SPEED_FLAGS: cache, first_sentence, race).

cache: Likho's local server reuses the prompt prefix it has already read (mlx_lm.server keeps KV caches). A reply's prompt starts with a system message that is the same for every turn of
the same persona, gender and label, and reading it costs ~0.5 s of the ~0.9 s the prompt takes. The first turn of each label would pay that cold, so at call start (when the call asks for it)
the system messages of the labels Likho writes are sent once, in the background, with max_tokens 1: from then on every first turn finds them cached. Replies are the same (checked in the speed report).
"""
import logging
import threading

log = logging.getLogger(__name__)

PRIME_USER = "Conversation so far:\nCustomer: ."


def system_messages(persona_style: dict, gender: str, fact_sheet: dict, labels) -> list[dict]:
    """[{label, messages}]: the system message of each label's prompt (as the writer builds it) with a placeholder user turn."""
    from voice_agent.reply_writer.prompt import build_prompt

    out = []
    for label in labels:
        p = build_prompt(persona_style, label, [{"role": "customer", "text": "."}], fact_sheet=fact_sheet, gender=gender, examples=[], pending_question=None, with_rules=False, retrieved=[])
        out.append({"label": label, "messages": [{"role": "system", "content": p.system}, {"role": "user", "content": PRIME_USER}]})
    return out


def prime_cache(chat, persona_style: dict, gender: str, fact_sheet: dict, labels) -> threading.Thread:
    """Warm the local server's prompt cache for `labels` in a background thread; never blocks the call and never raises. `chat` is local_chat(...) (max_tokens is overridden to 1 by a
    separate client built from the same URL)."""
    from voice_agent.reply_writer.local_chat import local_chat

    def run() -> None:
        try:
            prime = local_chat(getattr(chat, "base_url", None), max_tokens=1, temperature=0.0, timeout_s=30.0)
            for item in system_messages(persona_style, gender, fact_sheet, labels):
                prime(item["messages"])
        except Exception:
            log.info("prompt cache priming stopped", exc_info=True)

    thread = threading.Thread(target=run, name="likho-prime", daemon=True)
    thread.start()
    return thread
