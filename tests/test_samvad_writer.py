"""Samvaad writes the words (TECH-91), toggled per call, default off: the writer's checks and fallbacks, which replies it may word, and the session path. Offline: a fake chat, no paid call."""
import asyncio
import time
from types import SimpleNamespace

import pytest

from voice_agent.flow.controller import Reply, Utterance
from voice_agent.flow.record import CallRecord, Turn
from voice_agent.config import Settings
from voice_agent.personas import load_persona
from voice_agent.samvad_writer import SamvadWriter, writable

FACTS = {"facts": [{"id": "free_visit", "text": "पहली visit free है"}, {"id": "financing", "text": "EMI के options हैं"}]}
GOOD = "जी बिल्कुल, EMI के options भी हैं। तो पहली free visit रख लें?"


@pytest.fixture(autouse=True)
def _every_moment_is_a_writer_moment(monkeypatch):
    """These tests exercise the writer's mechanics on whatever moment they set up; which moments the writer is offered at is tested in tests/reply_writer/test_writer_gate.py."""
    monkeypatch.setattr("voice_agent.samvad_writer.writer_may_write", lambda label: True)


def record(label_intent="objection", detected="price", last="solar bahut mehenga hai"):
    rec = CallRecord("c", "Pankaj", 0.0)
    rec.turns = [Turn("bot", "आपने solar के लिए enquiry की थी?", 1.0, line_id="intro"), Turn("customer", last, 2.0, intent=label_intent, detected=detected)]
    return rec


def moves(*ids):
    return [Utterance(i, f"[{i}] कितना बिल आता है?" if i.startswith("ask_") else f"[{i}]", "warm", None) for i in ids]


def make(chat, persona="pari", timeout=1.5):
    return SamvadWriter(chat, load_persona(persona), FACTS, timeout_s=timeout, index=SimpleNamespace(similar=lambda ctx, label, gender, k: [{"customer": "mehenga hai", "reply": "जी बिल्कुल", "call_id": "ex1", "label": "price"}]))


async def test_a_good_reply_is_written_with_its_label_examples_and_latency():
    seen = []

    def chat(messages):
        seen.append(messages)
        return GOOD

    w = make(chat)
    text = await w.write(moves("rebuttal_price", "ask_bill"), record())
    assert text == GOOD and w.last_meta["source"] == "written" and w.last_meta["reason"] is None and w.last_meta["label"] == "price"
    assert w.last_meta["example_ids"] == ["ex1"] and isinstance(w.last_meta["ms"], int)
    system = seen[0][0]["content"]
    assert "Pari" in system and "woman" in system and "जी बिल्कुल" in " ".join(m["content"] for m in seen[0])  # the persona and its gender are in the system message, the retrieved example as a user/assistant turn


async def test_the_persona_and_its_gender_come_from_the_call():
    seen = []
    w = make(lambda m: (seen.append(m), "जी बिल्कुल, EMI के options भी हैं। तो पहली free visit रख लें?")[1], persona="rohit")
    text = await w.write(moves("rebuttal_price", "ask_bill"), record())
    assert text and w.last_meta["source"] == "written" and "Rohit" in seen[0][0]["content"] and "a man" in seen[0][0]["content"]
    w2 = make(lambda m: "जी मैं बता सकती हूँ, EMI के options भी हैं। तो पहली free visit रख लें?", persona="rohit")  # the feminine form for a man: not said
    assert await w2.write(moves("rebuttal_price", "ask_bill"), record()) is None and "gender" in w2.last_meta["reason"]


@pytest.mark.parametrize("bad,why", [("आपको 50% की बचत होगी guaranteed।", "facts"), ("hello thanks for your time and interest friend", "script"),
                                     (" ".join(["शब्द"] * 40), "too_long"), ("", "empty")])
async def test_a_reply_that_fails_a_check_is_not_said_and_the_reason_is_kept(bad, why):
    w = make(lambda m: bad)
    assert await w.write(moves("rebuttal_price", "ask_bill"), record()) is None
    assert w.last_meta["source"] == "fallback" and why in w.last_meta["reason"] and w.last_meta["reason"].startswith("check:")


async def test_a_slow_chat_times_out_and_an_error_falls_back():
    def slow(messages):
        time.sleep(0.5)
        return GOOD

    w = make(slow, timeout=0.1)
    assert await w.write(moves("rebuttal_price", "ask_bill"), record()) is None and w.last_meta["reason"] == "slow"

    def broken(messages):
        raise RuntimeError("boom")

    w = make(broken)
    assert await w.write(moves("rebuttal_price", "ask_bill"), record()) is None and w.last_meta["source"] == "fallback" and w.last_meta["reason"] == "error:RuntimeError"


async def test_after_a_no_a_reply_that_keeps_selling_is_not_said():
    w = make(lambda m: "सिर्फ़ 5 मिनट दीजिए, एक बार तो visit देख लीजिए।")
    rec = record(label_intent="not_interested", detected=None, last="nahi chahiye")
    assert await w.write(moves("rebuttal_not_interested", "ask_bill"), rec) is None and "pushes_after_no" in w.last_meta["reason"]


async def test_the_pending_question_is_always_asked_by_the_reply():
    w = make(lambda m: "ठीक है, समझ गई।")  # an ordinary answer with a question pending: the reply must ask it
    rec = record(label_intent="answer", detected=None, last="3000")
    assert await w.write(moves("ack_1", "ask_bill"), rec) is None and "missing_pending_question" in w.last_meta["reason"]
    w = make(lambda m: "अच्छा जी, ठीक है। और घर किसके नाम पर है?")
    assert await w.write(moves("ack_1", "ask_bill"), rec) == "अच्छा जी, ठीक है। और घर किसके नाम पर है?"
    w = make(lambda m: "जी बिल्कुल, EMI के options भी हैं।")  # an objection answer: the approved pending question follows it
    text = await w.write(moves("rebuttal_price", "ask_bill"), record())
    assert text.startswith("जी बिल्कुल") and text.endswith("कितना बिल आता है?")


def test_only_an_answer_to_the_customer_is_worded_never_the_booking_a_gate_or_an_ending():
    def reply(branch, *ids, **kw):
        r = Reply([Utterance(i, i, "warm", None) for i in ids], **kw)
        r.branch = branch
        return r

    assert writable(reply("rebuttal", "rebuttal_price", "ask_bill")) and writable(reply("faq", "qa_price_total", "ask_bill")) and writable(reply("ask", "ack_1", "ask_meter"))
    for protected in (reply("ask", "close_offer"), reply("ask", "ask_preferred_day"), reply("close", "close_recap_1", "close_whatsapp"), reply("callback", "callback_confirm"),
                      reply("ask", "ask_owner_permission"), reply("rebuttal", "rebuttal_price", "price_quote_callback"), reply("hook", "pitch_visit"),
                      reply("rebuttal", "refuse_close", end_call=True), reply("ask", "handover", handover=True), reply("ask", "confirm_bill_low"), reply("hold", "hold_ok")):
        assert not writable(protected), [u.line_id for u in protected.utterances]
    locked = reply("ask", "ask_bill")
    locked.locked = True
    assert not writable(locked)


# ---------------------------------------------------------------- in a call

async def _call(tmp_path, chat, timeout=1.5):
    from test_session import natural_session, unlocked

    r = unlocked("ack_1", "ask_meter")
    r.branch = "ask"
    session, bus, player = natural_session(tmp_path, [r], responder=None, mode="script", delay=0.05)
    session.writer = SamvadWriter(chat, load_persona("pari"), FACTS, timeout_s=timeout, index=SimpleNamespace(similar=lambda *a: []))
    task = asyncio.create_task(session.run("Pankaj"))
    await asyncio.sleep(0.6)
    session.stop()
    return await asyncio.wait_for(task, 5)


async def test_a_call_with_the_writer_on_says_the_written_words_and_records_how(tmp_path):
    rec = await _call(tmp_path, lambda m: "अच्छा जी, ठीक है। और मीटर किसके नाम पर है?")
    gen = [t for t in rec.turns if t.speaker == "bot" and (t.line_id or "").startswith("gen:")]
    assert len(gen) == 1 and gen[0].text.startswith("अच्छा जी, ठीक है") and gen[0].generated is True
    assert gen[0].writer["source"] == "written" and gen[0].writer["reason"] is None and "ms" in gen[0].writer and "example_ids" in gen[0].writer


async def test_a_failed_check_says_the_approved_line_and_logs_why(tmp_path):
    rec = await _call(tmp_path, lambda m: "आपको 50% बचत होगी guaranteed।")
    bot = [t for t in rec.turns if t.speaker == "bot"]
    assert not any((t.line_id or "").startswith("gen:") for t in bot) and [t.line_id for t in bot][-2:] == ["ack_1", "ask_meter"]  # the script's own lines
    said = [t for t in bot if t.line_id == "ack_1"][0]
    assert said.fallback is True and said.writer["source"] == "fallback" and said.writer["reason"].startswith("check:")


async def test_a_slow_chat_says_the_approved_line(tmp_path):
    def slow(messages):
        time.sleep(0.6)
        return "अच्छा जी, ठीक है। और मीटर किसके नाम पर है?"

    rec = await _call(tmp_path, slow, timeout=0.1)
    said = [t for t in rec.turns if t.speaker == "bot" and t.line_id == "ack_1"][0]
    assert said.fallback is True and said.writer["reason"] == "slow"


async def test_without_the_writer_nothing_changes(tmp_path):
    from test_session import natural_session, unlocked

    r = unlocked("ack_1", "ask_meter")
    r.branch = "ask"
    session, bus, player = natural_session(tmp_path, [r], responder=None, mode="script", delay=0.05)
    assert session.writer is None
    task = asyncio.create_task(session.run("Pankaj"))
    await asyncio.sleep(0.6)
    session.stop()
    rec = await asyncio.wait_for(task, 5)
    assert [t.line_id for t in rec.turns if t.speaker == "bot"][-2:] == ["ack_1", "ask_meter"] and all(t.writer is None for t in rec.turns)


# ---------------------------------------------------------------- the toggle

def test_the_writer_is_built_only_when_the_call_asks_for_it_with_the_calls_persona(monkeypatch, tmp_path):
    from voice_agent.events import EventBus
    from voice_agent.objections import ObjectionLibrary
    from voice_agent.session import build_session

    monkeypatch.setattr("voice_agent.nlu.interpreter.sarvam_chat", lambda settings, **kw: (lambda m: "{}"))
    calls = SimpleNamespace(recording_path=lambda i: tmp_path / i, save=lambda r: None)
    lib = ObjectionLibrary(tmp_path / "lib")
    (tmp_path / "reply_writer").mkdir()
    for name in ("train.jsonl", "curated.jsonl"):
        (tmp_path / "reply_writer" / name).write_text("", encoding="utf-8")  # (the writer's data files, empty here)

    def build(**kw):
        return build_session(Settings(sarvam_api_key="x", data_dir=tmp_path), EventBus(), calls, "Pankaj", mic_factory=lambda: None, player=SimpleNamespace(), objections=lib, **kw)

    assert build().writer is None  # off by default
    on = build(samvad_writes=True)
    assert isinstance(on.writer, SamvadWriter) and on.writer.persona.id == "pari" and on.writer.gender == "female"
    import yaml
    import voice_agent.script_store as ss
    from voice_agent.lines import content_file, content_path

    store = ss.ScriptStore(ss.MemoryRepo())
    store.seed(content_path())
    data = yaml.safe_load(content_file("v7/lead_qualification.yaml").read_text(encoding="utf-8"))
    data["persona"] = "rohit"
    store.import_content(data, "3.0.0", note="rohit")
    store.mark("3.0.0", "candidate", note="c", by="c")
    store.mark("3.0.0", "stable", note="s", by="A")
    store.set_live("3.0.0")
    live = ss.LiveScript(store, ss.baseline_texts(content_path(), "Pari"))
    rohit = build(samvad_writes=True, persona="rohit", script=live)
    assert rohit.writer.persona.id == "rohit" and rohit.writer.gender == "male"


def test_the_toggle_is_on_by_default_when_the_data_files_are_there_and_unavailable_without_them(tmp_path):
    from fastapi.testclient import TestClient

    from voice_agent.app.server import create_app
    from voice_agent.call_options import CallOptions, samvad_writes_options
    from voice_agent.config import Settings
    from voice_agent.events import EventBus
    from voice_agent.samvad_writer import writer_available

    class FakeSession:
        async def run(self):
            await asyncio.sleep(30)

        def stop(self):
            pass

    base = tmp_path / "reply_writer"
    assert writer_available(tmp_path) is False
    base.mkdir()
    (base / "train.jsonl").write_text("", encoding="utf-8")
    assert writer_available(tmp_path) is False  # (both files are needed)
    (base / "curated.jsonl").write_text("", encoding="utf-8")
    assert writer_available(tmp_path) is True

    def run(present, body):
        started = []
        options = CallOptions(None)
        options.add(*samvad_writes_options(lambda: present))
        app = create_app(Settings(sarvam_api_key="x"), EventBus(), SimpleNamespace(list=lambda: []), lambda lead, mode, **chosen: (started.append(chosen), FakeSession())[1],
                         call_options=options, dist_dir=tmp_path / "nodist")
        with TestClient(app) as client:
            r = client.post("/api/calls", json={"lead_name": "Pankaj", **body})
            return r.status_code, (started[-1] if started else None), client.get("/api/call/options").json()

    for present in (True, False):
        code, chosen, options = run(present, {})
        assert options["samvad_writes"] is present and options["default_samvad_writes"] is present
        assert code == 200 and (chosen.get("samvad_writes") is True) == present  # nothing said: the default
        code, chosen, _ = run(present, {"samvad_writes": False})
        assert code == 200 and chosen.get("samvad_writes") is not True  # an explicit false opts out
    assert run(False, {"samvad_writes": True})[0] == 422 and run(True, {"samvad_writes": True})[1]["samvad_writes"] is True


def test_the_chat_may_answer_in_json_and_the_words_are_taken_out_of_it():
    from voice_agent.samvad_writer import _clean

    assert _clean('{"reply": "जी बिल्कुल।"}') == "जी बिल्कुल।" and _clean('{"text": "ठीक है"}') == "ठीक है" and _clean(' "ठीक है। " ') == "ठीक है।"
    assert _clean(None) == "" and _clean("{not json") == "{not json"


async def test_the_cost_of_the_writers_chat_calls_is_logged_per_turn_and_summed_on_the_call(tmp_path):
    def chat(messages):
        return "अच्छा जी, ठीक है। और मीटर किसके नाम पर है?"

    chat.last_meta = {"prompt_tokens": 1200, "completion_tokens": 40}
    w = make(chat)
    text = await w.write(moves("ack_1", "ask_meter"), record(label_intent="answer", detected=None, last="3000"))
    assert text and w.last_meta["tokens_in"] == 1200 and w.last_meta["tokens_out"] == 40
    assert w.last_meta["cost_inr"] == round(1200 * 10 / 1_000_000 + 40 * 25 / 1_000_000, 5)
    rec = await _call(tmp_path, chat)
    assert rec.writer_turns == 1 and rec.writer_cost_inr == pytest.approx(0.013) and rec.cost_inr >= rec.writer_cost_inr


# ---------------------------------------------------------------- protected lines after an answer are split off, not dropped; the wait is covered

def test_a_protected_line_after_an_answer_is_split_off_and_kept():
    from voice_agent.samvad_writer import split_reply

    def reply(branch, *ids, **kw):
        r = Reply([Utterance(i, i, "warm", None) for i in ids], **kw)
        r.branch = branch
        return r

    head, tail = split_reply(reply("rebuttal", "rebuttal_price", "intro"))
    assert [u.line_id for u in head] == ["rebuttal_price"] and [u.line_id for u in tail] == ["intro"]
    head, tail = split_reply(reply("faq", "qa_price_total", "pitch_visit"))
    assert [u.line_id for u in tail] == ["pitch_visit"]
    assert split_reply(reply("ask", "ack_1", "intro")) is None  # only an echo in front: nothing to word
    assert split_reply(reply("rebuttal", "refuse_close", end_call=True)) is None and split_reply(reply("rebuttal", "dnc_close", end_call=True)) is None  # the closes stay the script's
    assert split_reply(reply("rebuttal", "rebuttal_price", "close_offer")) is None  # the booking is never split
    assert split_reply(reply("hook", "intro")) is None


async def test_the_written_answer_is_followed_by_the_protected_line_in_its_own_words(tmp_path):
    from test_session import natural_session, unlocked

    r = unlocked("rebuttal_price", "intro")
    r.branch = "rebuttal"
    session, bus, player = natural_session(tmp_path, [r], responder=None, mode="script", delay=0.05)
    session.writer = SamvadWriter(lambda m: "जी बिल्कुल, EMI के options भी हैं।", load_persona("pari"), FACTS, index=SimpleNamespace(similar=lambda *a: []))
    task = asyncio.create_task(session.run("Pankaj"))
    await asyncio.sleep(0.6)
    session.stop()
    rec = await asyncio.wait_for(task, 5)
    gen = [t for t in rec.turns if t.speaker == "bot" and (t.line_id or "").startswith("gen:")]
    assert len(gen) == 1 and gen[0].line_id == "gen:rebuttal_price+intro" and gen[0].text.startswith("जी बिल्कुल, EMI") and gen[0].text.endswith("[intro scripted?]")


async def test_a_slow_writer_is_covered_by_a_short_filler_and_the_words_still_come(tmp_path):
    from test_session import natural_session, unlocked

    def slow(messages):
        time.sleep(1.6)
        return "अच्छा जी, ठीक है। और मीटर किसके नाम पर है?"

    r = unlocked("ack_1", "ask_meter")
    r.branch = "ask"
    session, bus, player = natural_session(tmp_path, [r], responder=None, mode="script", delay=0.05)
    session.writer = SamvadWriter(slow, load_persona("pari"), FACTS, index=SimpleNamespace(similar=lambda *a: []))
    assert session.writer.timeout_s == 3.0  # the writer may take 3 s (measured p95 about 2.4 s); the session waits for it
    task = asyncio.create_task(session.run("Pankaj"))
    await asyncio.sleep(3.0)
    session.stop()
    rec = await asyncio.wait_for(task, 6)
    bot = [t.line_id for t in rec.turns if t.speaker == "bot"]
    assert any((i or "").startswith("filler_") for i in bot), bot  # the customer did not hear silence
    assert any((i or "").startswith("gen:") for i in bot)


def test_hinglish_business_words_pass_the_check_and_an_english_sentence_does_not():
    from voice_agent.reply_writer.checks import check_reply

    said = "सही बात है, solar शुरू में महंगा लग सकता है। EMI और financing के options उपलब्ध हैं, exact terms visit पर समझाई जाएँगी। क्या मैं आपकी पहली free visit note कर लूँ?"
    assert check_reply(said, "female") == []  # (the live smoke reply that used to fall back for "financing", "terms", "note")
    assert check_reply("Our consultant will explain the financing terms and note your slot on the visit", "female")


# ---------------------------------------------------------------- the writer never speaks the customer's abuse back (the live harsh run found it)

@pytest.mark.parametrize("customer,reply", [("तुम लोग फ्रॉड हो, पैसे खाने वाले", "तुम लोग फ्रॉड हो, पैसे खाने वाले"),
                                             ("क्या बात है, पैसे पेड़ पे उगते हैं आपके", "पैसे पेड़ पे उगते हैं आपके"),
                                             ("बकवास बंद करो यार", "ऐसी")])
async def test_an_echo_of_the_customers_words_or_a_fragment_is_never_said(customer, reply):
    w = make(lambda m: reply)
    rec = record(label_intent="objection", detected="trust", last=customer)
    assert await w.write(moves("rebuttal_trust", "ask_bill"), rec) is None
    assert w.last_meta["source"] == "fallback" and w.last_meta["reason"].startswith("check:") and ("echoes" in w.last_meta["reason"] or "too_short" in w.last_meta["reason"])


async def test_the_prompt_ends_with_the_personas_name_and_the_do_not_echo_guard():
    seen = []

    def chat(messages):
        seen.append(messages)
        return GOOD

    w = make(chat, persona="rohit")
    await w.write(moves("rebuttal_price", "ask_bill"), record())
    last = seen[0][-1]["content"]
    assert last.rstrip().endswith("Rohit:") and "ONE reply only" in last and "Never repeat the customer's words" in last and "at most 2 short sentences" in last
