"""From Ashwin's 5.0.0 call (20261127-041955-4416): "मुझे बात नहीं करनी" got another question, and "फिर वही बात" got a handover that hung up. A refusal is a polite close
with no question; a person is arranged by callback until a live transfer exists; the call never ends on its own except for a refusal, a goodbye, a disqualification, a
wrong number, DNC or silence."""
import copy

import pytest
import yaml

from voice_agent.flow.record import Outcome
from voice_agent.lines import LineLibrary, content_file
from voice_agent.nlu import parsers
from voice_agent.objections import ObjectionLibrary
from voice_agent.textsim import TextCall, offline_interpret

EXTRA = [{"id": "refuse_close", "tone": "warm", "text": {"normal": ["ठीक है, माफ़ कीजिए परेशान किया। आपके समय के लिए धन्यवाद!"]}},
         {"id": "expert_callback_offer", "tone": "warm", "text": {"normal": ["मैं expert से आपको call करवा देती हूँ, कब ठीक रहेगा?"]}}]


@pytest.fixture(autouse=True)
def _clean_parsers():
    parsers.set_library_examples([], [])
    yield
    parsers.set_library_examples([], [])


def make(tmp_path, extra=True, live_transfer=False):
    data = yaml.safe_load(content_file("v5/lead_qualification.yaml").read_text(encoding="utf-8"))
    ids = {e["id"] for e in data["lines"]}
    if extra:
        data["lines"] += [copy.deepcopy(e) for e in EXTRA if e["id"] not in ids]
    call = TextCall("Ashwin", LineLibrary.from_data(copy.deepcopy(data), "t", tmp_path), offline_interpret,
                    objections=ObjectionLibrary(tmp_path / "bank", questions_seed_path=content_file("v5/questions.yaml")))
    call.controller.live_transfer = live_transfer
    return call


def ids(r):
    return [u.line_id for u in r.utterances if not u.line_id.startswith("ack_")]


async def go(call, *texts):
    call.start()
    r = None
    for t in texts:
        r = await call.say(t)
    return r


MID = ("haan", "haan", "haan")  # greeting, hook, pitch check: the timeline is asked next


@pytest.mark.parametrize("text", ["Ma'am मुझे बात नहीं करनी है, आप मेरे सवाल का जवाब ही नहीं दे रही हैं।", "मुझे बात नहीं करनी", "mujhe baat nahi karni", "रहने दो", "rehne do"])
async def test_a_refusal_is_a_polite_close_not_another_question(tmp_path, text):
    call = make(tmp_path)
    r = await go(call, *MID, text)
    assert r.end_call and ids(r) == ["refuse_close"] and call.record.outcome == Outcome.NOT_QUALIFIED and call.record.sub_outcome == "Not Interested"


async def test_a_refusal_falls_back_to_the_existing_close_in_a_script_without_the_line(tmp_path):
    call = make(tmp_path, extra=False)
    r = await go(call, *MID, "मुझे बात नहीं करनी")
    assert r.end_call and ids(r) == ["nq_close"]


async def test_a_refusal_with_an_answer_in_it_is_not_a_refusal(tmp_path):
    call = make(tmp_path)
    r = await go(call, *MID, "रहने दो, बिल 3000 आता है")
    assert not r.end_call


async def test_repeated_annoyance_never_hands_over_it_offers_the_expert_by_callback(tmp_path):
    from voice_agent.nlu.types import Intent, Interpretation, Sentiment

    async def complaining(text, record):
        return Interpretation(Intent.OTHER, {}, sentiment=Sentiment.IRRITATED, source="llm")

    call = make(tmp_path)
    call.controller.interpret = complaining
    await go(call, *MID)
    await call.say("Ma'am आप मेरी बात समझ नहीं रही हैं")
    await call.say("Ma'am फिर वही बात")
    r = await call.say("Ma'am फिर वही बात।")
    assert not r.end_call and not r.handover and ids(r) == ["expert_callback_offer"]
    assert call.record.stage == "callback_time" and call.record.sub_outcome == "Call Back - Expert"
    await call.say("kal shaam 5 baje")
    assert call.record.outcome == Outcome.CALLBACK and call.record.sub_outcome == "Call Back - Expert" and "handover" not in [t.line_id for t in call.record.turns]


async def test_a_request_for_a_person_is_a_callback_unless_a_live_transfer_exists(tmp_path):
    call = make(tmp_path)
    r = await go(call, *MID, "kisi insaan se baat karao")
    assert not r.end_call and not r.handover and ids(r) == ["expert_callback_offer"] and call.record.fields["expert_callback"] is True
    call = make(tmp_path, live_transfer=True)
    r = await go(call, *MID, "kisi insaan se baat karao")
    assert r.end_call and r.handover and ids(r) == ["handover"] and call.record.outcome == Outcome.HANDOVER


async def test_without_the_expert_line_the_callback_time_is_asked_in_the_scripts_own_words(tmp_path):
    call = make(tmp_path, extra=False)
    r = await go(call, *MID, "kisi insaan se baat karao")
    assert not r.end_call and ids(r) == ["ask_callback_time"] and call.record.sub_outcome == "Call Back - Expert"


async def test_the_call_does_not_end_by_itself_on_unclear_answers_at_a_question(tmp_path):
    call = make(tmp_path)
    await go(call, *MID, "kuch mahine mein")  # now at the bill question
    for text in ("hmm", "kya", "pata nahi kya bol rahe ho", "achha achha", "theek hai theek hai"):
        r = await call.say(text)
        assert not r.handover and call.record.outcome != Outcome.HANDOVER, text


async def test_a_bare_no_to_the_bill_over_1500_question_is_confirmed_before_it_ends_the_call(tmp_path):
    """From the human replay: "Mam mai Indore abhi nahi aa raha hu" was heard as a no to "is the bill over 1,500?" and closed the call."""
    call = make(tmp_path)
    await go(call, *MID, "kuch mahine mein", "dekhte hain")  # the bill is asked a second time, as "over 1,500?"
    r = await call.say("Mam mai Indore abhi nahi aa raha hu.")
    assert not r.end_call and call.record.outcome is None and ids(r)[-1] in ("confirm_bill_low", "ask_bill_over_1500", "ask_bill")


# ------------------------------------------------------------ a second "not interested": one offer to call later

LATER = {"id": "offer_callback_later", "tone": "empathetic", "text": {"normal": ["कोई बात नहीं। आगे कभी solar का सोचें, तो मैं बाद में call करूँ?"]}}


async def _second_no(tmp_path, with_line=True):
    data = yaml.safe_load(content_file("v5/lead_qualification.yaml").read_text(encoding="utf-8"))
    ids_ = {e["id"] for e in data["lines"]}
    data["lines"] += [copy.deepcopy(e) for e in EXTRA if e["id"] not in ids_] + ([copy.deepcopy(LATER)] if with_line else [])
    call = TextCall("Ashwin", LineLibrary.from_data(copy.deepcopy(data), "t", tmp_path), offline_interpret,
                    objections=ObjectionLibrary(tmp_path / "bank", questions_seed_path=content_file("v5/questions.yaml")))
    call.controller.live_transfer = False
    await go(call, *MID)
    await call.say("mujhe interest nahi hai")
    return call, await call.say("nahi nahi interest nahi hai")


async def test_a_second_not_interested_gets_one_offer_to_call_later_and_a_yes_is_a_callback(tmp_path):
    call, r = await _second_no(tmp_path)
    assert ids(r) == ["offer_callback_later"] and not r.end_call
    r = await call.say("haan theek hai")
    assert call.record.stage == "callback_time" and call.record.outcome == Outcome.CALLBACK and not r.end_call


async def test_a_no_to_the_later_offer_is_a_polite_close_and_a_stop_request_is_respected(tmp_path):
    call, r = await _second_no(tmp_path)
    r = await call.say("nahi")
    assert r.end_call and ids(r) == ["refuse_close"] and call.record.sub_outcome == "Not Interested"
    call, r = await _second_no(tmp_path)
    r = await call.say("call mat karo")
    assert r.end_call and call.record.outcome == Outcome.DO_NOT_CALL


async def test_without_the_later_line_a_second_not_interested_ends_as_before(tmp_path):
    call, r = await _second_no(tmp_path, with_line=False)
    assert ids(r) == ["ask_callback_time"] and not r.end_call  # (a second no after a rebuttal: the callback is offered once, as ask_callback_time without the gentler line)
    r = await call.say("नहीं, रखो")
    assert r.end_call and ids(r) == ["refuse_close"]  # (the polite close the script has for a refusal)
