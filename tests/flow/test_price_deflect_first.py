"""Script 6.1.0 (flow flag price_deflect_first): the price ladder in Ashwin's order. 1st cost ask: the quote is in the first visit. 2nd: the factors and the bill, for the
size (no subsidy figure). 3rd: a quote callback. Then the expert callback. Ashwin's 041955 call must follow this order."""
import copy

import pytest
import yaml

from voice_agent.flow.controller import flow_problems
from voice_agent.lines import LineLibrary, content_file
from voice_agent.nlu import parsers
from voice_agent.objections import ObjectionLibrary
from voice_agent.nlu.types import Intent, Interpretation, Sentiment
from voice_agent.textsim import TextCall, offline_interpret

ASHWIN = {
    "लगवाने से पहले Ma'am मुझे cost जानना था।": Interpretation(Intent.OBJECTION, {"objection_type": "price"}, source="llm"),
    "EMI और financing के options हैं, but पैसा कितना लगता है लगवाने का, वो बताइए।": Interpretation(Intent.QUESTION, {}, source="llm"),
    "Ma'am आप मेरी बात समझ नहीं रही हैं, मैं क्या पूछ रहा हूँ? पहले मेरी बात का जवाब दीजिए।": Interpretation(Intent.COMPLAINT, {}, sentiment=Sentiment.IRRITATED, source="llm"),
    "पहले मुझे cost बताइए कि cost कितना लगता है इसका।": Interpretation(Intent.OBJECTION, {"objection_type": "price"}, source="llm"),
    "मैं visit का cost नहीं पूछ रहा हूँ, मैं solar लगवाने का cost पूछ रहा हूँ।": Interpretation(Intent.QUESTION, {}, faq_id="price_total", source="llm"),
}


async def ashwin_reads(text, record):
    return ASHWIN.get(text) or await offline_interpret(text, record)


def ids(r):
    return [u.line_id for u in r.utterances if not u.line_id.startswith("ack_")]


def texts(r):
    return " ".join(u.text for u in r.utterances)


async def go(call, *said):
    call.start()
    r = None
    for t in said:
        r = await call.say(t)
    return r


@pytest.fixture(autouse=True)
def _clean_parsers():
    parsers.set_library_examples([], [])
    yield
    parsers.set_library_examples([], [])


def make(tmp_path, interpret=None, flags=None):
    data = yaml.safe_load(content_file("v7/lead_qualification.yaml").read_text(encoding="utf-8"))
    data["flow"].update(flags or {})
    call = TextCall("Ashwin", LineLibrary.from_data(copy.deepcopy(data), "t", tmp_path), interpret or offline_interpret,
                    objections=ObjectionLibrary(tmp_path / "bank", questions_seed_path=content_file("v7/questions.yaml")))
    call.controller.live_transfer = False
    return call


MID = ("haan", "haan", "haan")
ASK1, ASK2, ASK3, ASK4 = list(ASHWIN)[0], list(ASHWIN)[1], list(ASHWIN)[3], list(ASHWIN)[4]


async def test_ashwins_call_follows_the_new_order_deflect_then_factors_then_quote_callback_then_the_expert(tmp_path):
    call = make(tmp_path, ashwin_reads)
    await go(call, *MID)
    said = []
    r = await call.say(ASK1)
    assert ids(r) == ["price_deflect"]  # the quote is in the first visit; the bill is not asked here (the 2nd ask's factors line invites it)
    r = await call.say(ASK2)
    assert ids(r) == ["price_factors", "price_factors_ask"] and call.record.stage == "bill"
    r = await call.say(ASK3)
    assert ids(r) == ["price_quote_callback"]
    r = await call.say(ASK4)
    assert ids(r)[0] in ("expert_callback_offer", "ask_callback_time") and call.record.stage == "callback_time" and not r.end_call
    said = [t.line_id for t in call.record.turns if t.speaker == "bot"]
    assert said.count("ask_bill") == 0 and "handover" not in said and "price_size_estimate" not in said and "price_bridge_ask" not in said


async def test_the_bill_after_the_factors_gets_the_size_without_a_subsidy_figure(tmp_path):
    call = make(tmp_path, ashwin_reads)
    await go(call, *MID, ASK1, ASK2)
    r = await call.say("3000 aata hai")
    out = ids(r)
    assert out[0] == "price_size_only" and out[-1] == "ask_meter" and "चार" in texts(r)
    assert "subsidy" not in texts(r).lower() and "सब्सिडी" not in texts(r) and "हज़ार रुपये" not in texts(r)


async def test_a_bill_already_known_at_the_2nd_ask_gets_the_size_at_once(tmp_path):
    call = make(tmp_path, ashwin_reads)
    await go(call, *MID, ASK1)
    call.record.fields["bill_amount"] = 4500
    r = await call.say(ASK2)
    assert ids(r)[0] == "price_size_only" and "पाँच" in texts(r) and "price_factors_ask" not in ids(r) and "price_factors" not in ids(r)


async def test_below_1500_the_size_line_has_no_figures(tmp_path):
    call = make(tmp_path)
    call.start()
    call.record.fields["bill_amount"] = 1000
    assert "kW" not in call.controller._price_estimate().text


async def test_every_cost_ask_gets_a_different_reply(tmp_path):
    call = make(tmp_path, ashwin_reads)
    await go(call, *MID)
    seen = []
    for text in (ASK1, ASK2, ASK3, ASK4):
        r = await call.say(text)
        seen.append(ids(r)[0])
        if call.record.stage == "callback_time":
            break
    assert len(set(seen)) == len(seen)


def test_the_flag_needs_its_lines_and_cannot_be_both_orders():
    assert flow_problems({"price_deflect_first": True}) == []  # (no subsidy_cap needed: no subsidy figure)
    assert any("use one" in p for p in flow_problems({"price_ladder": True, "subsidy_cap": "x", "price_deflect_first": True}))
    from voice_agent.flow.controller import REQUIRED_LINES

    assert {"price_deflect", "price_factors", "price_factors_ask", "price_size_only", "price_quote_callback", "expert_callback_offer"} == set(REQUIRED_LINES["price_deflect_first"])


async def test_without_its_lines_the_flag_is_left_off_not_a_crash(tmp_path):
    data = yaml.safe_load(content_file("v7/lead_qualification.yaml").read_text(encoding="utf-8"))
    data["lines"] = [e for e in data["lines"] if e["id"] != "price_deflect"]
    call = TextCall("Ashwin", LineLibrary.from_data(copy.deepcopy(data), "t", tmp_path), ashwin_reads,
                    objections=ObjectionLibrary(tmp_path / "bank", questions_seed_path=content_file("v7/questions.yaml")))
    await go(call, *MID)
    r = await call.say(ASK1)
    assert "price_deflect" not in ids(r) and call.controller._price_asks == 0
