import asyncio
import threading
import time
from types import SimpleNamespace

import pytest

from voice_agent.flow.record import CallRecord, Turn
from voice_agent.nlu.responder import load_fact_sheet
from voice_agent.personas import Persona
from voice_agent.samvad_writer import SamvadWriter

ASK = "महीने का बिजली बिल कितना आता है?"
GOOD = "जी बिल्कुल। EMI और financing के options उपलब्ध हैं, exact terms visit पर बताई जाएँगी।"
MOVES = [SimpleNamespace(line_id="rebuttal_price", text="x"), SimpleNamespace(line_id="ask_bill", text=ASK)]


def record(customer=None):
    r = CallRecord(call_id="c", lead_name="x", started_at=0.0)
    r.turns = [Turn("bot", "बिल कितना आता है?", 0)]
    if customer:
        r.turns.append(Turn("customer", customer, 1, intent="objection", detected="price"))
    return r


class Model:
    """A stand-in for local_chat: .stream(messages, stop) feeds the reply in pieces and honours the stop callback (a cut closes the stream, as the real client does)."""

    def __init__(self, reply=GOOD, piece_s=0.02, pieces=30, first_slow=None):
        self.first_slow = first_slow  # seconds per piece for the FIRST call only (the prestart that turns out wasted); later calls use piece_s
        self.reply, self.piece_s, self.calls, self.closed_early = reply, piece_s, 0, 0
        self.backend = "samvad"
        self.last_meta = None
        self.pieces = pieces

    def __call__(self, messages):
        raise AssertionError("the 0.4 path streams")

    def stream(self, messages, stop):
        self.calls += 1
        step = max(1, len(self.reply) // self.pieces)
        for i in range(step, len(self.reply) + step, step):
            time.sleep(self.first_slow if (self.first_slow and self.calls == 1) else self.piece_s)
            cut = stop(self.reply[:i])
            if cut is not None:
                self.closed_early += 1
                return cut
        return self.reply


@pytest.fixture(autouse=True)
def v04(monkeypatch):
    monkeypatch.setenv("SAMVAD_WRITER_PROMPT", "0.4")


def writer(model):
    return SamvadWriter(model, Persona(id="pari", name="Pari", gender="female", style={"name": "Pari", "style": []}), load_fact_sheet(), index=None)


def test_a_prestart_the_final_confirms_is_reused_and_not_started_again():
    m = Model()
    w = writer(m)
    t = threading.Thread(target=w.prestart, args=("price", "बहुत महँगा", record(), ASK))
    t.start()
    t.join(5)  # the model call ran while the customer was still speaking
    assert m.calls == 1
    out = asyncio.run(w.write(MOVES, record("बहुत महँगा है")))
    assert out is not None and out.endswith(ASK) and m.calls == 1  # the final started with the partial's words: no second call
    meta = w.last_meta
    assert meta["prestarted"] is True and meta["prestart"]["hit"] and meta["prestart"]["gen_ms"] >= 0 and meta["attempts"][0]["prestarted"] is True and meta["backend_used"] == "samvad"


def test_a_final_that_differs_from_the_partial_drops_the_prestart_and_writes_normally():
    m = Model(piece_s=0.01, pieces=60, first_slow=0.05)  # the prestart is slow: still running when the final arrives; the real call is fast
    w = writer(m)
    threading.Thread(target=w.prestart, args=("price", "बहुत महँगा", record(), ASK)).start()
    time.sleep(0.2)
    started = time.perf_counter()
    out = asyncio.run(w.write(MOVES, record("नहीं बिल बहुत कम आता है")))
    assert out is not None and m.calls == 2  # the real call ran
    assert time.perf_counter() - started < 5
    assert w.last_meta["prestarted"] is False and w.last_meta["prestart"]["reason"] == "final_differs_from_partial"
    time.sleep(0.3)
    assert m.closed_early >= 1  # the wasted stream was closed, not left generating


def test_a_changed_label_or_pending_question_is_a_miss():
    m = Model()
    w = writer(m)
    w.prestart("price", "बहुत महँगा", record(), ASK)
    r = record("बहुत महँगा है")
    out = asyncio.run(w.write([SimpleNamespace(line_id="rebuttal_price", text="x"), SimpleNamespace(line_id="ask_meter", text="meter किसके नाम पर है?")], r))
    assert out is not None and w.last_meta["prestart"]["reason"] == "pending_changed" and m.calls == 2


def test_nothing_starts_without_the_0_4_streaming_path_a_pending_question_an_objection_label_or_enough_words(monkeypatch):
    m = Model()
    w = writer(m)
    w.prestart("price", "बहुत महँगा", record(), None)  # no pending question
    w.prestart("annoyance", "बहुत महँगा है यह", record(), ASK)  # a calm label
    w.prestart("price", "महँगा", record(), ASK)  # one word
    w.prestart("greeting", "बहुत महँगा है", record(), ASK)  # not a label the writer words
    assert m.calls == 0 and w._pre is None
    monkeypatch.setenv("SAMVAD_WRITER_PROMPT", "0.3")
    w.prestart("price", "बहुत महँगा है", record(), ASK)
    assert m.calls == 0


def test_a_prestart_that_the_turn_does_not_use_is_stopped_and_noted():
    m = Model(piece_s=0.05, pieces=60)
    w = writer(m)
    threading.Thread(target=w.prestart, args=("price", "बहुत महँगा", record(), ASK)).start()
    time.sleep(0.2)
    r = record("मतलब क्या?")  # a clarification: not a writer moment, the script re-asks
    assert asyncio.run(w.write(MOVES, r)) is None
    assert w._pre is None and w.last_meta["prestarted"] is False and w.last_meta["prestart"]["reason"] == "unused"
    time.sleep(0.3)
    assert m.closed_early >= 1


def test_a_prestart_whose_reply_fails_the_checks_against_the_final_is_not_used():
    m = Model(reply="Ramesh")
    w = writer(m)
    w.prestart("price", "बहुत महँगा", record(), ASK)
    out = asyncio.run(w.write(MOVES, record("बहुत महँगा है")))
    assert out is None and w.last_meta["prestarted"] is False and w.last_meta["prestart"]["reason"].startswith("check:")
