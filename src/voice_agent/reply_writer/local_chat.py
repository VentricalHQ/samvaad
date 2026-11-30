"""Samvaad's own writer backend (TECH-91): a chat callable that talks to a local OpenAI-compatible server (mlx_lm.server loading Qwen3 + the LoRA adapter on the Mac host).

local_chat(base_url) -> chat(messages) -> str, the same shape as nlu.interpreter.sarvam_chat, so the SamvadWriter, its checks, timeout and approved-line fallback are unchanged. The
call costs ₹0 (no `prompt_tokens` are reported, which is what the writer's cost log reads) and the record says backend "samvad". Qwen3's thinking mode is switched off for every
request. stdlib only.
"""
import json
import logging
import os
import re
import threading
import time
import urllib.request

DEFAULT_URL = os.environ.get("SAMVAD_WRITER_URL", "http://host.docker.internal:8090")  # the Mac host, as the kind pod sees it
THINK = re.compile(r"<think>.*?</think>", re.S)


def writer_urls() -> dict[str, str]:
    """The writer servers by adapter version, from SAMVAD_WRITER_URLS (JSON, e.g. {"0.4.1": ":8091", "0.4.2": ":8092"}); ":8091" means the default host with that port.
    Empty (the variable unset or unreadable) = one server, DEFAULT_URL, no per-call version."""
    try:
        raw = json.loads(os.environ.get("SAMVAD_WRITER_URLS") or "{}")
    except ValueError:
        return {}
    host = DEFAULT_URL.rsplit(":", 1)[0]
    return {str(v): (host + u if str(u).startswith(":") else str(u)).rstrip("/") for v, u in raw.items()} if isinstance(raw, dict) else {}


def writer_url(version: str) -> str | None:
    """The server of this adapter version, or None when the version is not configured."""
    return writer_urls().get(version)


log = logging.getLogger(__name__)
REPETITION_PENALTY = 1.15  # greedy decoding of a small model can loop ("आप बता दीजिए जी आप बता दीजिए जी ..."): the same penalty and context as the evaluation (samvad-writer/gen.py REP_PEN)
REPETITION_CONTEXT = 40


def local_chat(base_url: str | None = None, *, model: str = "default_model", temperature: float = 0.3, max_tokens: int = 120, timeout_s: float = 3.0,
               repetition_penalty: float = REPETITION_PENALTY, version: str | None = None):
    url = (base_url or DEFAULT_URL).rstrip("/") + "/v1/chat/completions"

    def chat(messages: list[dict]) -> str:
        start = time.perf_counter()
        body = json.dumps({"model": model, "messages": messages, "temperature": temperature, "max_tokens": max_tokens, "stream": False,
                           "repetition_penalty": repetition_penalty, "repetition_context_size": REPETITION_CONTEXT,
                           "chat_template_kwargs": {"enable_thinking": False}}).encode("utf-8")
        req = urllib.request.Request(url, data=body, headers={"Content-Type": "application/json"})
        with urllib.request.urlopen(req, timeout=timeout_s) as resp:
            data = json.load(resp)
        text = THINK.sub("", data["choices"][0]["message"]["content"] or "").strip()
        usage = data.get("usage") or {}
        chat.last_meta = {"backend": "samvad", "finish_reason": data["choices"][0].get("finish_reason"), "ms": round(1000 * (time.perf_counter() - start)),
                          "local_prompt_tokens": usage.get("prompt_tokens"), "local_completion_tokens": usage.get("completion_tokens")}  # (no prompt_tokens/completion_tokens: ₹0)
        if version:
            chat.last_meta |= {"writer_version": version, "writer_url": url.rsplit("/v1/", 1)[0]}
        return text

    def stream(messages: list[dict], stop) -> str:
        """The same request, streamed: after each piece `stop(text so far)` may return the final text, and the connection is closed (the server stops generating). Faster than waiting for
        the whole reply when the rest is known (the pending question, which is appended word for word)."""
        start = time.perf_counter()
        body = json.dumps({"model": model, "messages": messages, "temperature": temperature, "max_tokens": max_tokens, "stream": True,
                           "repetition_penalty": repetition_penalty, "repetition_context_size": REPETITION_CONTEXT,
                           "chat_template_kwargs": {"enable_thinking": False}}).encode("utf-8")
        req = urllib.request.Request(url, data=body, headers={"Content-Type": "application/json"})
        text, cut = "", None
        with urllib.request.urlopen(req, timeout=timeout_s) as resp:
            for line in resp:
                line = line.decode("utf-8").strip()
                if not line.startswith("data:") or line.endswith("[DONE]"):
                    continue
                choice = (json.loads(line[5:]).get("choices") or [{}])[0]
                text += (choice.get("delta") or {}).get("content") or ""
                cut = stop(THINK.sub("", text))
                if cut is not None:
                    break
        out = THINK.sub("", text).strip() if cut is None else cut
        chat.last_meta = {"backend": "samvad", "finish_reason": "stop_early" if cut is not None else "stream_end", "ms": round(1000 * (time.perf_counter() - start)),
                          "local_prompt_tokens": None, "local_completion_tokens": None}
        if version:
            chat.last_meta |= {"writer_version": version, "writer_url": url.rsplit("/v1/", 1)[0]}
        return out

    chat.stream = stream
    chat.backend = "samvad"
    chat.writer_version = version  # the adapter version this call asked for (None = the server's default adapter); the writer's turn meta and the call record say it
    chat.writer_url = url.rsplit("/v1/", 1)[0]
    chat.base_url = base_url
    chat.last_meta = None
    chat.model_name = model
    return chat


def warm_up(base_url: str | None = None, *, model: str = "default_model") -> threading.Thread:
    """One tiny request in the background, so the server's first real turn is not the cold one: the first request after the server has sat idle took 8.7 s (then ~1.1 s each), which blew
    the 1.5 s timeout in call 7cff. Never blocks the call, never raises."""
    def run() -> None:
        try:
            local_chat(base_url, model=model, max_tokens=4, temperature=0.0, timeout_s=30.0)([{"role": "user", "content": "नमस्ते"}])
        except Exception:
            log.info("samvad writer warm-up failed", exc_info=True)

    thread = threading.Thread(target=run, name="samvad-warmup", daemon=True)
    thread.start()
    return thread


def available(base_url: str | None = None, timeout_s: float = 0.6) -> bool:
    """Is the local server answering (GET /v1/models)? Checked when a call starts: if not, the call uses the script, never a half-working writer."""
    try:
        with urllib.request.urlopen((base_url or DEFAULT_URL).rstrip("/") + "/v1/models", timeout=timeout_s):
            return True
    except Exception:
        return False


def up_versions(timeout_s: float = 0.6) -> list[str]:
    """The configured adapter versions whose server answers now (for the call options)."""
    return [v for v, u in writer_urls().items() if available(u, timeout_s)]
