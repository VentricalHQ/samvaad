"""Script 6 (flow flag price_ladder): from Ashwin's 5.0.0 call (20261127-041955-4416), where he asked what it costs six times and got a different dodge each time, each
followed by the bill question, then a hang-up. A cost ask is never dodged twice: the size through the bill, then a quote callback, then an expert callback."""
import copy

import pytest
import yaml

from voice_agent.flow.controller import flow_problems
from voice_agent.flow.record import Outcome
from voice_agent.lines import LineLibrary, content_file
from voice_agent.nlu import parsers
from voice_agent.nlu.types import Intent, Interpretation, Sentiment
from voice_agent.objections import ObjectionLibrary
from voice_agent.textsim import TextCall, offline_interpret

CAP = "अठहत्तर हज़ार रुपये"


@pytest.fixture(autouse=True)
def _clean_parsers():
    parsers.set_library_examples([], [])
    yield
    parsers.set_library_examples([], [])


def make(tmp_path, script="v6", interpret=None):
    data = yaml.safe_load(content_file(f"{script}/lead_qualification.yaml").read_text(encoding="utf-8"))
    call = TextCall("Ashwin", LineLibrary.from_data(copy.deepcopy(data), "t", tmp_path), interpret or offline_interpret,
                    objections=ObjectionLibrary(tmp_path / "bank", questions_seed_path=content_file(f"{script}/questions.yaml")))
    call.controller.live_transfer = False
    return call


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


MID = ("haan", "haan", "haan")  # greeting, hook, pitch check: the timeline is asked next

# What the model read, turn by turn, in Ashwin's call (the saved intents)
ASHWIN = {
    "लगवाने से पहले Ma'am मुझे cost जानना था।": Interpretation(Intent.OBJECTION, {"objection_type": "price"}, source="llm"),
    "EMI और financing के options हैं, but पैसा कितना लगता है लगवाने का, वो बताइए।": Interpretation(Intent.QUESTION, {}, source="llm"),
    "Ma'am आप मेरी बात समझ नहीं रही हैं, मैं क्या पूछ रहा हूँ? पहले मेरी बात का जवाब दीजिए।": Interpretation(Intent.COMPLAINT, {}, sentiment=Sentiment.IRRITATED, source="llm"),
    "पहले मुझे cost बताइए कि cost कितना लगता है इसका।": Interpretation(Intent.OBJECTION, {"objection_type": "price"}, source="llm"),
    "मैं visit का cost नहीं पूछ रहा हूँ, मैं solar लगवाने का cost पूछ रहा हूँ।": Interpretation(Intent.QUESTION, {}, faq_id="price_total", source="llm"),
    "Ma'am फिर वही बात।": Interpretation(Intent.COMPLAINT, {}, sentiment=Sentiment.IRRITATED, source="llm"),
}


async def ashwin_reads(text, record):
    return ASHWIN.get(text) or await offline_interpret(text, record)


async def test_ashwins_call_gets_the_size_bridge_then_a_quote_callback_then_an_expert_callback_and_the_bill_is_asked_once(tmp_path):
    call = make(tmp_path, interpret=ashwin_reads)
    await go(call, *MID)
    said, replies = [], []
    for text in ASHWIN:
        r = await call.say(text)
        replies.append(ids(r))
        said += ids(r)
        if r.end_call or call.record.stage == "callback_time":
            break  # (the expert callback is being arranged: the call goes on from there, it does not end)
    assert replies[0] == ["price_bridge_ask"]  # the size bridge on the first ask: the bill, asked once, for the size
    assert replies[1] == ["price_quote_callback"] and replies[2] == ["price_handover_offer"]
    assert replies[3][0] in ("expert_callback_offer", "ask_callback_time")  # then the callback is arranged
    assert said.count("ask_bill") == 0 and "handover" not in said and "question_noted" not in said and "apology_short" not in said
    assert len(set(said)) == len(said)  # never the same reply twice for the concern
    assert call.record.stage == "callback_time" and not r.end_call and not call.ended and call.record.sub_outcome == "Call Back - Expert"
    await call.say("kal shaam 5 baje")
    assert call.record.outcome == Outcome.CALLBACK and call.record.sub_outcome == "Call Back - Expert"


async def test_the_bill_given_after_the_bridge_gets_the_size_and_the_subsidy_then_the_next_question(tmp_path):
    call = make(tmp_path, interpret=ashwin_reads)
    await go(call, *MID)
    r = await call.say("लगवाने से पहले Ma'am मुझे cost जानना था।")
    assert ids(r) == ["price_bridge_ask"] and call.record.stage == "bill"
    r = await call.say("3000 aata hai")
    out = ids(r)
    assert out[0] == "price_size_estimate" and out[-1] == "ask_meter"  # the size line, then the next question
    assert "चार" in texts(r) and CAP in texts(r) and "₹" not in texts(r)  # 3,000 -> 4 kW; the subsidy "up to"; no price
    assert call.record.fields["bill_amount"] == 3000


@pytest.mark.parametrize("bill,kw", [(1800, "तीन"), (2499, "तीन"), (2500, "चार"), (4000, "चार"), (4500, "पाँच")])
async def test_the_size_follows_the_published_bill_ranges(tmp_path, bill, kw):
    call = make(tmp_path)
    call.start()
    call.record.fields["bill_amount"] = bill
    assert f"{kw} kW" in call.controller._price_estimate().text


async def test_below_1500_there_is_no_size_sentence(tmp_path):
    call = make(tmp_path)
    call.start()
    call.record.fields["bill_amount"] = 1000
    estimate = call.controller._price_estimate()
    assert "kW" not in estimate.text and CAP in estimate.text


async def test_a_bill_already_known_at_the_first_ask_gets_the_estimate_and_the_pending_question(tmp_path):
    call = make(tmp_path, interpret=ashwin_reads)
    await go(call, *MID, "3000 aata hai")  # (answers the timeline loosely and then the bill)
    call.record.fields["bill_amount"] = 3000
    r = await call.say("लगवाने से पहले Ma'am मुझे cost जानना था।")
    assert ids(r)[0] == "price_size_estimate" and not r.end_call and len(ids(r)) == 2


async def test_a_yes_to_the_quote_callback_arranges_the_callback_and_a_no_goes_back_to_the_question(tmp_path):
    for answer, arranged in (("haan theek hai", True), ("nahi", False)):
        call = make(tmp_path, interpret=ashwin_reads)
        await go(call, *MID, "लगवाने से पहले Ma'am मुझे cost जानना था।", "EMI और financing के options हैं, but पैसा कितना लगता है लगवाने का, वो बताइए।")
        r = await call.say(answer)
        if arranged:
            assert call.record.stage == "callback_time" and call.record.sub_outcome == "Call Back - Expert"
        else:
            assert call.record.stage != "callback_time" and not r.end_call and call.record.outcome is None
            r = await call.say("पहले मुझे cost बताइए कि cost कितना लगता है इसका।")
            assert ids(r) == ["price_handover_offer"]  # the next cost ask is the third rung, not a repeat


async def test_a_question_about_the_visit_charge_is_not_a_cost_ask(tmp_path):
    call = make(tmp_path)
    await go(call, *MID)
    r = await call.say("visit free hai kya?")
    assert "price_bridge_ask" not in ids(r) and call.controller._price_asks == 0


async def test_without_the_flag_the_old_flow_is_unchanged(tmp_path):
    call = make(tmp_path, script="v5", interpret=ashwin_reads)
    await go(call, *MID)
    r = await call.say("लगवाने से पहले Ma'am मुझे cost जानना था।")
    assert "price_bridge_ask" not in ids(r) and call.controller._price_asks == 0


def test_the_flag_needs_its_lines_and_a_subsidy_ceiling():
    assert flow_problems({"price_ladder": True, "subsidy_cap": CAP}) == []
    assert any("subsidy_cap" in p for p in flow_problems({"price_ladder": True}))
    assert any("non-empty" in p for p in flow_problems({"subsidy_cap": ""}))
