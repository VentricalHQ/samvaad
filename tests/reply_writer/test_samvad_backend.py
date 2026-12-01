"""The switch from Sarvam's chat to Samvaad's own writer, and SARVAM_LLM=off (TECH-91). Offline: a fake local server on 127.0.0.1, no Sarvam call."""
import asyncio
import json
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer

import pytest

from voice_agent.config import Settings
from voice_agent.nlu.interpreter import Interpreter, LLMDisabled, llm_enabled, sarvam_chat
from voice_agent.reply_writer.local_chat import available, local_chat

SEEN: list[dict] = []


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def do_GET(self):
        self.send_response(200 if self.path == "/v1/models" else 404)
        self.end_headers()
        self.wfile.write(b"{}")

    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        SEEN.append(body)
        out = {"choices": [{"message": {"content": "<think>\n\n</think>\n\nजी बिल्कुल, EMI के options भी हैं।"}, "finish_reason": "stop"}], "usage": {"prompt_tokens": 410, "completion_tokens": 14}}
        data = json.dumps(out).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.end_headers()
        self.wfile.write(data)


@pytest.fixture(scope="module")
def server():
    srv = HTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{srv.server_address[1]}"
    srv.shutdown()


def test_the_local_chat_posts_the_same_messages_with_thinking_off_and_costs_nothing(server):
    SEEN.clear()
    chat = local_chat(server)
    assert chat([{"role": "system", "content": "s"}, {"role": "user", "content": "u"}]) == "जी बिल्कुल, EMI के options भी हैं।"  # the think block is dropped
    req = SEEN[0]
    assert req["messages"][1]["content"] == "u" and req["chat_template_kwargs"] == {"enable_thinking": False} and req["stream"] is False
    assert req["repetition_penalty"] == 1.15 and req["repetition_context_size"] == 40  # a looping small model is held back at the server
    meta = chat.last_meta
    assert meta["backend"] == "samvad" and "prompt_tokens" not in meta and meta["local_prompt_tokens"] == 410 and chat.backend == "samvad"  # no prompt_tokens: the writer logs ₹0


def test_availability_is_a_quick_look_and_a_dead_server_is_not_available(server):
    assert available(server) is True
    assert available("http://127.0.0.1:1", timeout_s=0.2) is False


def test_the_writer_records_the_backend_and_the_cost_is_zero_for_samvad(server):
    from types import SimpleNamespace

    from voice_agent.flow.record import CallRecord, Turn
    from voice_agent.nlu.responder import load_fact_sheet
    from voice_agent.personas import Persona
    from voice_agent.samvad_writer import SamvadWriter

    writer = SamvadWriter(local_chat(server), Persona(id="pari", name="Pari", gender="female", style={"name": "Pari", "style": []}), load_fact_sheet(), index=None)
    record = CallRecord(call_id="c", lead_name="x", started_at=0.0)
    record.turns = [Turn("bot", "बिल कितना आता है?", 0), Turn("customer", "बहुत महँगा है", 1, intent="objection", detected="price")]
    text = asyncio.run(writer.write([SimpleNamespace(line_id="rebuttal_price", text="x")], record))
    assert text and writer.last_meta["backend"] == "samvad" and writer.last_meta["source"] == "written" and writer.last_meta.get("cost_inr", 0) == 0
    system = SEEN[-1]["messages"][0]["content"]
    assert "Never state a price" not in system and "Examples of how good callers" not in system and "a woman" in system  # Samvaad's own model gets the SHORT prompt it was fine-tuned on


def test_sarvam_llm_off_stops_every_chat_call_and_the_interpreter_falls_back_quietly(monkeypatch):
    monkeypatch.setenv("SARVAM_LLM", "off")
    assert llm_enabled() is False
    chat = sarvam_chat(Settings(sarvam_api_key="x"))
    with pytest.raises(LLMDisabled):
        chat([{"role": "user", "content": "hi"}])
    from voice_agent.flow.record import CallRecord

    interp = Interpreter(chat, {})
    got = asyncio.run(interp("कुछ अजीब सा बोला", CallRecord(call_id="c", lead_name="x", started_at=0.0)))
    assert got.intent.value == "other" and interp.errors >= 1  # the parsers and Samvaad's models carry on; no exception reaches the call
    monkeypatch.setenv("SARVAM_LLM", "on")
    assert llm_enabled() is True


def test_the_post_call_review_and_natural_mode_are_off_with_sarvam_llm_off(monkeypatch):
    from voice_agent.session import _learning_enabled

    assert _learning_enabled(Settings(sarvam_api_key="x"))
    monkeypatch.setenv("SARVAM_LLM", "off")
    assert not _learning_enabled(Settings(sarvam_api_key="x"))


def _builder(monkeypatch, tmp_path):
    from types import SimpleNamespace

    from voice_agent.events import EventBus
    from voice_agent.objections import ObjectionLibrary
    from voice_agent.session import build_session

    monkeypatch.setattr("voice_agent.nlu.interpreter.sarvam_chat", lambda settings, **kw: (lambda m: "{}"))
    calls = SimpleNamespace(recording_path=lambda i: tmp_path / i, save=lambda r: None)
    lib = ObjectionLibrary(tmp_path / "lib")
    (tmp_path / "reply_writer").mkdir(exist_ok=True)
    for name in ("train.jsonl", "curated.jsonl"):
        (tmp_path / "reply_writer" / name).write_text("", encoding="utf-8")
    return lambda **kw: build_session(Settings(sarvam_api_key="x", data_dir=tmp_path), EventBus(), calls, "Pankaj", mic_factory=lambda: None, player=SimpleNamespace(), objections=lib, **kw)


def test_the_call_picks_the_writer_backend_and_never_a_half_working_one(monkeypatch, tmp_path):
    build = _builder(monkeypatch, tmp_path)
    monkeypatch.delenv("WRITER_BACKEND", raising=False)
    assert getattr(build(samvad_writes=True).writer.chat, "backend", "sarvam") == "sarvam"  # the default
    monkeypatch.setattr("voice_agent.reply_writer.local_chat.available", lambda *a, **k: True)
    assert build(samvad_writes=True, writer_backend="samvad").writer.chat.backend == "samvad"  # per call
    monkeypatch.setenv("WRITER_BACKEND", "samvad")
    assert build(samvad_writes=True).writer.chat.backend == "samvad"  # the server's default
    assert getattr(build(samvad_writes=True, writer_backend="sarvam").writer.chat, "backend", "sarvam") == "sarvam"  # a call can still choose the other
    monkeypatch.setattr("voice_agent.reply_writer.local_chat.available", lambda *a, **k: False)
    down = build(samvad_writes=True, writer_backend="samvad").writer  # the local server is not answering at call start: Sarvam writes every turn, and says why
    assert getattr(down.chat, "backend", "sarvam") == "sarvam" and down.pre_attempts[0]["reason"] == "unavailable"
    monkeypatch.setenv("SARVAM_LLM", "off")
    assert build(samvad_writes=True, writer_backend="samvad").writer is None  # no Samvaad and no Sarvam: the script
    monkeypatch.setenv("SARVAM_LLM", "on")


def test_with_sarvam_llm_off_the_sarvam_writer_is_never_built_but_samvads_is(monkeypatch, tmp_path):
    build = _builder(monkeypatch, tmp_path)
    monkeypatch.setenv("SARVAM_LLM", "off")
    assert build(samvad_writes=True, writer_backend="sarvam").writer is None
    monkeypatch.setattr("voice_agent.reply_writer.local_chat.available", lambda *a, **k: True)
    assert build(samvad_writes=True, writer_backend="samvad").writer.chat.backend == "samvad"
    assert build(mode="natural").responder is None  # Natural mode needs the chat API too


def test_the_start_call_request_accepts_the_backend_and_refuses_an_unknown_one():
    from fastapi.testclient import TestClient

    from voice_agent.app.server import StartCall

    assert StartCall(lead_name="x", writer_backend="samvad").writer_backend == "samvad"
    with pytest.raises(Exception):
        StartCall(lead_name="x", writer_backend="gpt")


# ---------------------------------------------------------------- call memory (a long call: what is known and what was already answered)
def _long_call():
    from voice_agent.flow.record import CallRecord, Turn

    r = CallRecord(call_id="c", lead_name="x", started_at=0.0)
    r.fields = {"bill_amount": 3000, "roof_type": "rcc", "city": "Pune", "owner_phone": "9999999999", "meter_status": "self"}
    first = "जी बिल्कुल। EMI और financing के options उपलब्ध हैं, exact terms visit पर बताई जाएँगी।"
    filler = [("बिल तीन हज़ार आता है", "answer", None, "ask_meter", "और meter किसके नाम पर है?"), ("मेरे नाम पे", "answer", None, "ask_roof_type", "छत किस चीज़ की है?"),
              ("लेंटर वाली", "answer", None, "ask_roof_area", "छत का area कितना होगा?"), ("चार सौ फ़ीट", "answer", None, "ask_property", "घर independent है?")]
    turns = [("इतना महँगा है", "objection", "price", "rebuttal_price", first)] + filler * 2 + [("फिर भी बहुत महँगा लग रहा है यार", "objection", "price", None, None)]
    t = 0.0
    for said, intent, detected, line_id, reply in turns:
        r.turns.append(Turn("customer", said, t, intent=intent, detected=detected))
        if reply:
            r.turns.append(Turn("bot", reply, t + 1, line_id=line_id))
        t += 2
    return r, first


def test_the_memory_block_has_the_known_facts_without_private_ones_and_the_topics_already_answered():
    from voice_agent.reply_writer.prompt import call_memory

    record, first = _long_call()
    assert len(record.turns) >= 17  # a long call: the writer's own context window (6 turns) no longer holds the first price answer
    memory, previous = call_memory(record.fields, record.turns, "price")
    assert "bill 3000" in memory and "roof rcc" in memory and "city Pune" in memory and "9999999999" not in memory  # a whitelist of captured facts, no phone numbers
    assert "never ask for or question" in memory and "Already answered this call: price" in memory and "AGAIN" in memory and "जैसा मैंने बताया," in memory
    assert previous == first
    assert len(memory.split()) <= 110  # compact: about 150 tokens
    other, none = call_memory(record.fields, record.turns, "trust")
    assert none is None and "AGAIN" not in other  # a topic not asked before is not "again"


def test_asked_the_same_thing_twice_the_second_reply_differs_and_begins_with_the_as_i_said_form():
    from types import SimpleNamespace

    from voice_agent.nlu.responder import load_fact_sheet
    from voice_agent.personas import Persona
    from voice_agent.samvad_writer import SamvadWriter

    record, first = _long_call()
    prompts = []

    def model(messages):  # a model that does what the memory block says
        prompts.append(messages)
        system = messages[0]["content"]
        return json.dumps({"reply": "जैसा मैंने बताया, EMI के options हैं और बाकी expert visit पर बता देंगे।" if "AGAIN" in system else first}, ensure_ascii=False)

    writer = SamvadWriter(model, Persona(id="pari", name="Pari", gender="female", style={"name": "Pari", "style": []}), load_fact_sheet(), index=None)
    text = asyncio.run(writer.write([SimpleNamespace(line_id="rebuttal_price", text="x")], record))
    assert text.startswith("जैसा मैंने बताया,") and text != first and writer.last_meta["source"] == "written"
    system = prompts[0][0]["content"]
    assert "CALL MEMORY" in system and "bill 3000" in system and "Already answered this call: price" in system and "asking about price AGAIN" in system


def test_a_reply_that_just_repeats_the_earlier_answer_is_refused_and_the_script_line_is_said():
    from types import SimpleNamespace

    from voice_agent.nlu.responder import load_fact_sheet
    from voice_agent.personas import Persona
    from voice_agent.samvad_writer import SamvadWriter

    record, first = _long_call()
    writer = SamvadWriter(lambda m: json.dumps({"reply": first}, ensure_ascii=False), Persona(id="pari", name="Pari", gender="female", style={"name": "Pari", "style": []}), load_fact_sheet(), index=None)
    assert asyncio.run(writer.write([SimpleNamespace(line_id="rebuttal_price", text="x")], record)) is None
    assert writer.last_meta["source"] == "fallback" and "repeat:same_answer" in writer.last_meta["reason"]
    from voice_agent.reply_writer.checks import repeat_problems

    assert repeat_problems("जी बिल्कुल। EMI और financing के options हैं, terms visit पर expert बताएँगे।", first) == ["repeat:no_as_i_said"]  # reuses much of it without the form
    assert repeat_problems("जैसा मैंने बताया, EMI के options हैं, expert visit पर बताएँगे।", first) == []
    assert repeat_problems("बिलकुल अलग बात", first) == []


# ---------------------------------------------------------------- the enforced chain: Samvaad, then Sarvam, then the approved script line
def _writer(primary, backup=None, **kw):
    from voice_agent.nlu.responder import load_fact_sheet
    from voice_agent.personas import Persona
    from voice_agent.samvad_writer import SamvadWriter

    def tag(fn, name):
        fn.backend = name
        return fn

    return SamvadWriter(tag(primary, "samvad"), Persona(id="pari", name="Pari", gender="female", style={"name": "Pari", "style": []}), load_fact_sheet(), index=None,
                        backup_chat=tag(backup, "sarvam") if backup else None, **kw)


def _price_call():
    from voice_agent.flow.record import CallRecord, Turn

    r = CallRecord(call_id="c", lead_name="x", started_at=0.0)
    r.turns = [Turn("bot", "बिल कितना आता है?", 0), Turn("customer", "बहुत महँगा है", 1, intent="objection", detected="price")]
    return r


GOOD = "जी बिल्कुल। EMI और financing के options उपलब्ध हैं, exact terms visit पर बताई जाएँगी।"


def _run(w):
    from types import SimpleNamespace

    return asyncio.run(w.write([SimpleNamespace(line_id="rebuttal_price", text="x")], _price_call()))


def test_samvad_that_answers_well_is_the_writer_and_sarvam_is_not_called():
    sarvam_calls = []
    w = _writer(lambda m: GOOD, lambda m: sarvam_calls.append(m) or GOOD)
    assert _run(w) == GOOD and sarvam_calls == []
    assert w.last_meta["backend_used"] == "samvad" and no_ms(w.last_meta["attempts"]) == [{"backend": "samvad", "reason": None}] and w.last_meta["source"] == "written"


def test_a_late_samvad_falls_to_sarvam_in_the_same_turn_and_the_attempts_say_why():
    import time

    def slow(messages):
        time.sleep(1.0)
        return GOOD

    w = _writer(slow, lambda m: json.dumps({"reply": GOOD}, ensure_ascii=False), primary_timeout_s=0.1)
    assert _run(w) == GOOD
    assert w.last_meta["backend_used"] == "sarvam" and no_ms(w.last_meta["attempts"]) == [{"backend": "samvad", "reason": "slow"}, {"backend": "sarvam", "reason": None}]
    assert all(isinstance(a["ms"], int) and a["ms"] >= 0 for a in w.last_meta["attempts"])  # each attempt says how long it took (call 7cff: why was Samvaad slow?)


def test_an_erroring_or_check_failing_samvad_falls_to_sarvam_and_if_sarvam_fails_too_the_script_line_is_said():
    def broken(messages):
        raise RuntimeError("server gone")

    w = _writer(broken, lambda m: GOOD)
    assert _run(w) == GOOD and no_ms(w.last_meta["attempts"])[0] == {"backend": "samvad", "reason": "error:RuntimeError"} and w.last_meta["backend_used"] == "sarvam"
    w = _writer(lambda m: "Ramesh", lambda m: GOOD)  # a reply that fails check_reply (a fragment in Roman letters)
    assert _run(w) == GOOD and w.last_meta["attempts"][0]["reason"].startswith("check:") and w.last_meta["backend_used"] == "sarvam"
    w = _writer(lambda m: "Ramesh", lambda m: "Confirm visit scheduling")
    assert _run(w) is None
    assert w.last_meta["source"] == "fallback" and w.last_meta["backend_used"] == "script" and [a["backend"] for a in w.last_meta["attempts"]] == ["samvad", "sarvam"]
    assert all(a["reason"] for a in w.last_meta["attempts"])  # every failure has its reason


def test_the_backup_gets_only_what_is_left_of_the_three_second_turn_budget():
    import time

    seen = {}

    def slow_primary(messages):
        time.sleep(0.5)
        return "Ramesh"

    def backup(messages):
        seen["called"] = True
        return GOOD

    w = _writer(slow_primary, backup, timeout_s=0.55, primary_timeout_s=0.5)  # the first try uses up the budget
    assert _run(w) is None and "called" not in seen and no_ms(w.last_meta["attempts"])[-1] == {"backend": "samvad", "reason": "check:too_short:1,script:not_mostly_devanagari,script:too_much_english:1.00"} or w.last_meta["attempts"][-1]["reason"] == "no_time"
    assert w.last_meta["backend_used"] == "script"


def test_the_short_prompt_goes_to_samvad_and_the_full_prompt_with_memory_to_sarvam():
    prompts = {}

    def samvad(messages):
        prompts["samvad"] = messages
        return "Ramesh"

    def sarvam(messages):
        prompts["sarvam"] = messages
        return json.dumps({"reply": GOOD}, ensure_ascii=False)

    _run(_writer(samvad, sarvam))
    assert "Never state a price" not in prompts["samvad"][0]["content"] and "Reply in Hindi written in Devanagari" not in prompts["samvad"][0]["content"]
    assert "ONE reply only" not in prompts["samvad"][-1]["content"]  # the guard text is not in what Samvaad was trained on
    assert prompts["sarvam"][0]["content"].startswith("Reply in Hindi written in Devanagari") and "ONE reply only" in prompts["sarvam"][-1]["content"]


def test_a_call_that_starts_with_the_samvad_server_down_uses_sarvam_every_turn_and_says_so(monkeypatch, tmp_path):
    build = _builder(monkeypatch, tmp_path)
    monkeypatch.setattr("voice_agent.reply_writer.local_chat.available", lambda *a, **k: False)
    w = build(samvad_writes=True, writer_backend="samvad").writer
    assert w.pre_attempts == [{"backend": "samvad", "reason": "unavailable"}] and w.backup_chat is None
    monkeypatch.setattr("voice_agent.reply_writer.local_chat.available", lambda *a, **k: True)
    chain = build(samvad_writes=True, writer_backend="samvad").writer
    assert chain.chat.backend == "samvad" and chain.backup_chat is not None and chain.pre_attempts == []  # Samvaad first, Sarvam its backup
    monkeypatch.setenv("SARVAM_LLM", "off")
    assert build(samvad_writes=True, writer_backend="samvad").writer.backup_chat is None  # no Sarvam at all: Samvaad alone, then the script line
    monkeypatch.setenv("SARVAM_LLM", "on")
    assert build(samvad_writes=True, writer_backend="sarvam").writer.backup_chat is None  # "Sarvam" is Sarvam alone, as before


def test_the_options_say_which_backends_exist_the_default_and_whether_the_local_server_is_up():
    from voice_agent.call_options import samvad_writes_options

    provider, check = samvad_writes_options(lambda: True, lambda: False, lambda: "samvad")
    assert provider() == {"samvad_writes": True, "default_samvad_writes": True, "writer_backends": ["samvad", "sarvam"], "default_writer_backend": "samvad", "samvad_server_up": False}
    assert check({"samvad_writes": True}) is None
    assert samvad_writes_options(lambda: True)[0]()["default_writer_backend"] == "sarvam"


def test_the_call_summary_counts_who_said_each_written_turn():
    from voice_agent.flow.record import CallRecord

    r = CallRecord(call_id="c", lead_name="x", started_at=0.0)
    assert r.writer_used == {}
    r.writer_used["samvad"] = r.writer_used.get("samvad", 0) + 1
    assert CallRecord.from_dict(r.to_dict()).writer_used == {"samvad": 1}


# ---------------------------------------------------------------- "brain: samvad": Samvaad end to end, Sarvam's chat only as the writer's backup
def test_a_samvad_brain_call_makes_no_sarvam_chat_call_except_the_writers_backup(monkeypatch, tmp_path):
    from voice_agent.nlu.interpreter import LLMDisabled

    made = []

    def fake_sarvam_chat(settings, **kw):
        def chat(messages):
            return "{}"

        chat.made_for = kw
        made.append(chat)
        return chat

    build = _builder(monkeypatch, tmp_path)
    monkeypatch.setattr("voice_agent.nlu.interpreter.sarvam_chat", fake_sarvam_chat)  # (counts every Sarvam chat client a call builds)
    monkeypatch.setattr("voice_agent.reply_writer.local_chat.available", lambda *a, **k: True)
    session = build(samvad_writes=True, writer_backend="samvad")
    with pytest.raises(LLMDisabled):
        session.interpreter.chat([{"role": "user", "content": "x"}])  # the interpreter cannot reach Sarvam: the parsers and Samvaad's models read the customer
    assert session.writer.backup_chat is not None and session.writer.backup_chat in made and len(made) == 1  # the ONLY Sarvam chat client of the call is the writer's backup
    assert session.writer.chat.backend == "samvad" and session.learning is False  # the post-call review (a Sarvam chat call) is off too
    made.clear()
    old = build(samvad_writes=True, writer_backend="sarvam")
    assert old.interpreter.chat in made and old.learning is True  # the Sarvam brain: as before


def test_the_start_call_request_has_the_brain_alias_for_the_writer_backend():
    from voice_agent.app.server import StartCall

    assert StartCall(lead_name="x", brain="samvad").brain == "samvad"
    with pytest.raises(Exception):
        StartCall(lead_name="x", brain="gpt")


def test_posting_a_call_with_the_brain_reaches_the_session_as_the_writer_backend(tmp_path):
    from fastapi.testclient import TestClient

    from voice_agent.app.server import create_app
    from voice_agent.events import EventBus

    seen = {}

    class FakeSession:
        async def run(self):
            await asyncio.sleep(30)

        def stop(self):
            pass

    def factory(lead_name, mode, **chosen):
        seen.update(chosen)
        return FakeSession()

    from types import SimpleNamespace

    app = create_app(Settings(sarvam_api_key="x", natural_mode=True), EventBus(), SimpleNamespace(list=lambda: []), factory, dist_dir=tmp_path / "nodist")
    with TestClient(app) as c:
        assert c.post("/api/calls", json={"lead_name": "Pankaj", "brain": "samvad"}).status_code == 200
        assert seen["writer_backend"] == "samvad" and "brain" not in seen


def test_samvad_is_only_offered_objection_moments():
    from voice_agent.samvad_writer import samvad_may_write

    for label in ("price", "trust", "competitor", "ask_family", "think_later", "not_interested", "roof_safety", "maintenance", "monsoon", "annoyance", "dnc"):
        assert samvad_may_write(label), label
    for label in (None, "", "answer", "other", "unspecified", "bill", "timeline", "question", "visit_free", "hurry", "subsidy_amount", "tenant"):
        assert not samvad_may_write(label), label


def test_at_an_answer_moment_there_is_no_writer_call_at_all_and_at_a_question_samvad_is_skipped_but_sarvam_writes():
    from types import SimpleNamespace

    from voice_agent.flow.record import CallRecord, Turn

    def call(label_intent, detected):
        r = CallRecord(call_id="c", lead_name="x", started_at=0.0)
        r.turns = [Turn("bot", "बिल कितना आता है?", 0), Turn("customer", "जी", 1, intent=label_intent, detected=detected)]
        return r

    calls = []
    w = _writer(lambda m: calls.append("samvad") or GOOD, lambda m: calls.append("sarvam") or json.dumps({"reply": GOOD}, ensure_ascii=False))
    assert asyncio.run(w.write([SimpleNamespace(line_id="ack_1", text="x")], call("answer", None))) is None
    assert calls == [] and w.last_meta["backend_used"] == "script" and w.last_meta["reason"] == "skipped:not_a_writer_moment"  # an ordinary answer: the script's line, no model asked
    asyncio.run(w.write([SimpleNamespace(line_id="x", text="x")], call("dont_know", None)))
    assert calls == []
    visit = "जी, दोनों visits free हैं और उनमें कोई commitment नहीं है।"
    w2 = _writer(lambda m: calls.append("samvad") or visit, lambda m: calls.append("sarvam") or json.dumps({"reply": visit}, ensure_ascii=False))
    assert asyncio.run(w2.write([SimpleNamespace(line_id="faq_x", text="x")], call("question", "visit_free"), topic="visit_free")) == visit  # a real question: allowed for the writer, not for Samvaad's own model
    assert calls == ["sarvam"] and w2.last_meta["backend_used"] == "sarvam" and w2.last_meta["attempts"][0] == {"backend": "samvad", "reason": "skipped:answer_moment"}
    calls.clear()
    w3 = _writer(lambda m: calls.append("samvad") or GOOD, lambda m: "unused")
    assert asyncio.run(w3.write([SimpleNamespace(line_id="rebuttal_price", text="x")], call("objection", "price"))) == GOOD and calls == ["samvad"]  # an objection: Samvaad is tried first


def no_ms(attempts):
    return [{k: v for k, v in a.items() if k != "ms"} for a in attempts]


def test_warm_up_sends_one_tiny_request_in_the_background_and_never_raises(monkeypatch):
    from voice_agent.reply_writer import local_chat as lc

    seen = []
    monkeypatch.setattr(lc, "local_chat", lambda *a, **k: (lambda messages: seen.append((k.get("max_tokens"), messages)) or "ok"))
    lc.warm_up().join(2)
    assert len(seen) == 1 and seen[0][0] == 4
    monkeypatch.setattr(lc, "local_chat", lambda *a, **k: (lambda messages: (_ for _ in ()).throw(OSError("down"))))
    lc.warm_up().join(2)  # a down server is not an error


def test_the_040_prompt_form_is_off_by_default_and_a_calm_label_never_gets_the_pending_question(monkeypatch):
    from voice_agent.samvad_writer import samvad_prompt_version

    monkeypatch.delenv("SAMVAD_WRITER_PROMPT", raising=False)  # (a developer's .env may set it: the default is what this checks)
    assert samvad_prompt_version() == "0.3"
    monkeypatch.setenv("SAMVAD_WRITER_PROMPT", "0.4")
    assert samvad_prompt_version() == "0.4"


def test_040_form_sends_memory_and_the_pending_question_to_samvad_only_when_enabled(monkeypatch):
    from types import SimpleNamespace

    ASK = "महीने का बिजली बिल कितना आता है?"
    seen = []

    def run(version):
        monkeypatch.setenv("SAMVAD_WRITER_PROMPT", version)
        w = _writer(lambda m: seen.append(m) or GOOD + " " + ASK)
        moves = [SimpleNamespace(line_id="rebuttal_price", text="x"), SimpleNamespace(line_id="ask_bill", text=ASK)]
        assert asyncio.run(w.write(moves, _price_call())) is not None

    run("0.4")
    user = seen[-1][1]["content"]
    assert f"End with this question, once, word for word, as the last thing you say: {ASK}" in user and user.endswith("Write Pari's next reply.")
    run("0.3")
    assert "End with this question, once, word for word" not in seen[-1][1]["content"]


def test_local_chat_stream_stops_early_and_closes(monkeypatch):
    import io
    import json as _json

    from voice_agent.reply_writer import local_chat as lc

    pieces = ["जी, ", "visit पर ", "बताएँगे। ", "महीने ", "का ", "बिजली ", "बिल ", "कितना"]
    body = b"".join(b"data: " + _json.dumps({"choices": [{"delta": {"content": p}}]}).encode() + b"\n\n" for p in pieces) + b"data: [DONE]\n\n"

    class Resp(io.BytesIO):
        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

    monkeypatch.setattr(lc.urllib.request, "urlopen", lambda *a, **k: Resp(body))
    chat = lc.local_chat("http://x")
    from voice_agent.reply_writer.prompt import stop_at_pending

    assert chat.stream([], lambda t: stop_at_pending("महीने का बिजली बिल कितना आता है?", t)) == "जी, visit पर बताएँगे।"
    assert chat.last_meta["finish_reason"] == "stop_early"
    assert chat.stream([], lambda t: None) == "".join(pieces).strip()


def test_040_streams_cuts_at_the_question_and_appends_it_verbatim(monkeypatch):
    from types import SimpleNamespace

    ASK = "महीने का बिजली बिल कितना आता है?"
    monkeypatch.setenv("SAMVAD_WRITER_PROMPT", "0.4")
    got = {}

    def primary(messages):
        raise AssertionError("0.4 with a pending question streams")

    def stream(messages, stop):
        got["cut"] = stop("जी बिल्कुल। EMI और financing के options उपलब्ध हैं। महीने का बिजली बिल")
        return got["cut"]

    primary.stream = stream
    w = _writer(primary)
    moves = [SimpleNamespace(line_id="rebuttal_price", text="x"), SimpleNamespace(line_id="ask_bill", text=ASK)]
    out = asyncio.run(w.write(moves, _price_call()))
    assert out == f"जी बिल्कुल। EMI और financing के options उपलब्ध हैं। {ASK}" and w.last_meta["source"] == "written"


def test_primary_timeout_is_configurable(monkeypatch):
    assert _writer(lambda m: GOOD).primary_timeout_s == 1.5
    monkeypatch.setenv("SAMVAD_PRIMARY_TIMEOUT_S", "2.2")
    assert _writer(lambda m: GOOD).primary_timeout_s == 2.2
    assert _writer(lambda m: GOOD, primary_timeout_s=0.9).primary_timeout_s == 0.9


def test_the_listener_is_chosen_at_call_start_with_a_sarvam_fallback_that_is_recorded(monkeypatch, tmp_path):
    from voice_agent.speech.stt import SttSession
    from voice_agent.speech.suno import SunoSession

    build = _builder(monkeypatch, tmp_path)
    s = build()
    assert s.listener_info == {"requested": "sarvam", "used": "sarvam", "reason": None} and isinstance(s.stt_factory(), SttSession)  # the default
    monkeypatch.setattr("voice_agent.speech.suno.available", lambda *a, **k: True)
    s = build(listener="suno")
    assert s.listener_info["used"] == "suno" and s.listener_info["reason"] is None and isinstance(s.stt_factory(), SunoSession)
    monkeypatch.setattr("voice_agent.speech.suno.available", lambda *a, **k: False)
    s = build(listener="suno")
    assert s.listener_info == {"requested": "suno", "used": "sarvam", "reason": "suno_unavailable"} and isinstance(s.stt_factory(), SttSession)  # down at call start: Sarvam, and it says so
    with pytest.raises(ValueError, match="listener must be"):
        build(listener="whisper")


def test_local_chat_stream_stops_early_and_closes(monkeypatch):
    import io
    import json as _json

    from voice_agent.reply_writer import local_chat as lc

    pieces = ["जी, ", "visit पर ", "बताएँगे। ", "महीने ", "का ", "बिजली ", "बिल ", "कितना"]
    body = b"".join(b"data: " + _json.dumps({"choices": [{"delta": {"content": p}}]}).encode() + b"\n\n" for p in pieces) + b"data: [DONE]\n\n"

    class Resp(io.BytesIO):
        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

    monkeypatch.setattr(lc.urllib.request, "urlopen", lambda *a, **k: Resp(body))
    chat = lc.local_chat("http://x")
    from voice_agent.reply_writer.prompt import stop_at_pending

    assert chat.stream([], lambda t: stop_at_pending("महीने का बिजली बिल कितना आता है?", t)) == "जी, visit पर बताएँगे।"
    assert chat.last_meta["finish_reason"] == "stop_early"
    assert chat.stream([], lambda t: None) == "".join(pieces).strip()


def test_040_streams_cuts_at_the_question_and_appends_it_verbatim(monkeypatch):
    from types import SimpleNamespace

    ASK = "महीने का बिजली बिल कितना आता है?"
    monkeypatch.setenv("SAMVAD_WRITER_PROMPT", "0.4")
    got = {}

    def primary(messages):
        raise AssertionError("0.4 with a pending question streams")

    def stream(messages, stop):
        got["cut"] = stop("जी बिल्कुल। EMI और financing के options उपलब्ध हैं। महीने का बिजली बिल")
        return got["cut"]

    primary.stream = stream
    w = _writer(primary)
    moves = [SimpleNamespace(line_id="rebuttal_price", text="x"), SimpleNamespace(line_id="ask_bill", text=ASK)]
    out = asyncio.run(w.write(moves, _price_call()))
    assert out == f"जी बिल्कुल। EMI और financing के options उपलब्ध हैं। {ASK}" and w.last_meta["source"] == "written"


def test_primary_timeout_is_configurable(monkeypatch):
    assert _writer(lambda m: GOOD).primary_timeout_s == 1.5
    monkeypatch.setenv("SAMVAD_PRIMARY_TIMEOUT_S", "2.2")
    assert _writer(lambda m: GOOD).primary_timeout_s == 2.2
    assert _writer(lambda m: GOOD, primary_timeout_s=0.9).primary_timeout_s == 0.9


# ---------------------------------------------------------------- experimental speed (each switch OFF by default)
def test_first_sentence_is_the_first_complete_sentence_only():
    from voice_agent.samvad_writer import first_sentence

    assert first_sentence("जी बिल्कुल, EMI के options हैं। एक") == "जी बिल्कुल, EMI के options हैं।"
    assert first_sentence("जी बिल्कुल, EMI के options हैं।") is None  # nothing follows yet: it may not be complete
    assert first_sentence("अच्छा। ठीक") is None  # fewer than 3 words


def _slow(seconds, reply=GOOD):
    import time

    def chat(messages):
        time.sleep(seconds)
        return reply

    return chat


def test_race_starts_sarvam_when_likho_is_slow_and_the_first_passing_reply_wins():
    import json as _json

    sar = lambda m: _json.dumps({"reply": GOOD}, ensure_ascii=False)  # noqa: E731
    w = _writer(_slow(1.2), sar)
    w.speed = {"race"}
    assert _run(w) == GOOD
    meta = w.last_meta
    assert meta["backend_used"] == "sarvam" and meta["ms"] < 1100  # Sarvam answered while Likho was still thinking
    by = {a["backend"]: a for a in meta["attempts"]}
    assert by["sarvam"]["reason"] is None and by["sarvam"].get("raced") and by["samvad"]["reason"] == "lost_race"


def test_race_keeps_likho_when_it_is_fast_and_without_the_switch_nothing_is_raced():
    import json as _json

    calls = []
    sar = lambda m: calls.append(1) or _json.dumps({"reply": GOOD}, ensure_ascii=False)  # noqa: E731
    w = _writer(_slow(0.1), sar)
    w.speed = {"race"}
    assert _run(w) == GOOD and w.last_meta["backend_used"] == "samvad" and calls == []  # fast: no backup started
    w2 = _writer(_slow(0.7), sar)  # no switch: sequential as before; Likho is slow but inside its 1.5 s
    assert _run(w2) == GOOD and w2.last_meta["backend_used"] == "samvad" and calls == []


def test_race_falls_through_to_the_backup_when_likho_fails_fast_and_records_both():
    import json as _json

    w = _writer(lambda m: "Ramesh", lambda m: _json.dumps({"reply": GOOD}, ensure_ascii=False))
    w.speed = {"race"}
    assert _run(w) == GOOD and [a["backend"] for a in w.last_meta["attempts"]] == ["samvad", "sarvam"] and w.last_meta["attempts"][0]["reason"].startswith("check:")


def test_first_sentence_is_told_while_the_stream_runs_and_only_when_the_switch_is_on(monkeypatch):
    from types import SimpleNamespace

    ASK = "महीने का बिजली बिल कितना आता है?"
    monkeypatch.setenv("SAMVAD_WRITER_PROMPT", "0.4")
    told = []

    def primary(messages):
        raise AssertionError("streams")

    def stream(messages, stop):
        text = "जी बिल्कुल, EMI और financing के options उपलब्ध हैं। exact terms visit पर "
        for i in range(8, len(text), 8):
            cut = stop(text[:i])
            if cut is not None:
                return cut
        return stop(text + ASK) or text

    primary.stream = stream
    moves = [SimpleNamespace(line_id="rebuttal_price", text="x"), SimpleNamespace(line_id="ask_bill", text=ASK)]
    w = _writer(primary)
    w.on_first_sentence = told.append
    assert asyncio.run(w.write(moves, _price_call())) and told == []  # switch off
    w2 = _writer(primary)
    w2.speed, w2.on_first_sentence = {"first_sentence"}, told.append
    assert asyncio.run(w2.write(moves, _price_call())) and told == ["जी बिल्कुल, EMI और financing के options उपलब्ध हैं।"]


def test_speed_switches_are_off_by_default_validated_and_cache_primes_the_label_prompts(monkeypatch, tmp_path):
    monkeypatch.setattr("voice_agent.reply_writer.local_chat.available", lambda *a, **k: True)
    primed = []
    monkeypatch.setattr("voice_agent.reply_writer.speed.prime_cache", lambda chat, style, gender, facts, labels: primed.append(list(labels)))
    build = _builder(monkeypatch, tmp_path)
    assert build(samvad_writes=True, writer_backend="samvad").writer.speed == set() and primed == []
    w = build(samvad_writes=True, writer_backend="samvad", speed=["cache", "race"]).writer
    assert w.speed == {"cache", "race"} and len(primed) == 1 and "price" in primed[0]
    with pytest.raises(ValueError, match="unknown speed switch"):
        build(samvad_writes=True, writer_backend="samvad", speed=["turbo"])


def test_system_messages_for_priming_are_the_systems_of_the_real_prompts():
    from voice_agent.nlu.responder import load_fact_sheet
    from voice_agent.personas import load_persona
    from voice_agent.reply_writer.prompt import build_prompt
    from voice_agent.reply_writer.speed import system_messages

    facts, who = load_fact_sheet(), load_persona("pari")
    item = system_messages(who.style, "female", facts, ["price"])[0]
    real = build_prompt(who.style, "price", [{"role": "customer", "text": "कितने का पड़ेगा?"}], fact_sheet=facts, gender="female", examples=[], pending_question=None, with_rules=False, retrieved=[])
    assert item["messages"][0]["content"] == real.system  # byte-equal: that is what makes the server's cached prefix match


def test_call_options_list_the_speed_switches_off_by_default_and_refuse_an_unknown_one():
    from voice_agent.call_options import speed_options

    provider, check = speed_options()
    assert provider() == {"speed_switches": ["cache", "first_sentence", "race"], "default_speed": []}
    assert check({"speed": ["cache"]}) is None and check({}) is None and "unknown speed switch" in check({"speed": ["turbo"]})
