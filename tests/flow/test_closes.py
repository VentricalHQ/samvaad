"""The calls that end (Ashwin, 27 Nov): "stop calling me" is a Do Not Call with the no-more-calls promise and never a callback; a plain "not interested" is a kind close with
no promise and a Future Follow Up in 90 days; "already installed" asks the company once (optional, kept as fields.competitor), then a polite goodbye with no pitch."""
import copy
from datetime import timedelta

import pytest
import yaml

from voice_agent.flow.record import Outcome
from frozen_content import content_file
from voice_agent.lines import LineLibrary
from voice_agent.nlu import parsers
from voice_agent.objections import ObjectionLibrary
from voice_agent.textsim import TextCall, offline_interpret

FOLDERS = ["v9", "live_sop", "v9_rohit", "v10_own", "v10_own_rohit"]


@pytest.fixture(autouse=True)
def _clean_parsers():
    parsers.set_library_examples([], [])
    yield
    parsers.set_library_examples([], [])


def ids(r):
    return [u.line_id for u in r.utterances if not u.line_id.startswith("ack_")]


def make(tmp_path, folder="v9"):
    data = yaml.safe_load(content_file(f"{folder}/lead_qualification.yaml").read_text(encoding="utf-8"))
    call = TextCall("Ashwin", LineLibrary.from_data(copy.deepcopy(data), "t", tmp_path), offline_interpret,
                    objections=ObjectionLibrary(tmp_path / "bank", questions_seed_path=content_file(f"{folder}/questions.yaml")))
    call.controller.live_transfer = False
    return call


@pytest.mark.parametrize("folder", FOLDERS)
def test_the_close_lines_are_in_every_script_and_say_what_was_approved(folder):
    data = yaml.safe_load(content_file(f"{folder}/lead_qualification.yaml").read_text(encoding="utf-8"))
    text = {e["id"]: e["text"]["normal"] for e in data["lines"]}
    assert text["dnc_close"] == ["माफ़ कीजिए आपको परेशान किया, आपको हमारी तरफ़ से दोबारा call नहीं आएगा। आपका दिन शुभ हो, धन्यवाद!"]
    assert "कोई बात नहीं, धन्यवाद! आपका दिन शुभ हो।" in text["refuse_close"] and not any("call" in t or "फोन" in t for t in text["refuse_close"])
    assert text["ask_competitor"] == ["अच्छा, बढ़िया! किस company से लगवाया था, अगर बताना चाहें?"]


@pytest.mark.parametrize("folder", ["v9", "live_sop", "v10_own_rohit"])
@pytest.mark.parametrize("said", ["मुझे दोबारा call मत करना, number हटा दो", "stop calling me"])
async def test_stop_calling_is_do_not_call_with_no_callback(tmp_path, folder, said):
    call = make(tmp_path, folder)
    call.start()
    await call.say("haan")
    r = await call.say(said)
    assert ids(r) == ["dnc_close"] and r.end_call and call.record.outcome == Outcome.DO_NOT_CALL and "callback_time" != call.record.stage


@pytest.mark.parametrize("folder", ["v9", "live_sop", "v9_rohit", "v10_own"])
async def test_a_plain_not_interested_that_refused_no_callback_is_a_future_follow_up_in_90_days_with_no_promise(tmp_path, folder):
    call = make(tmp_path, folder)
    call.start()
    await call.say("haan")
    r = await call.say("मुझे बात नहीं करनी")  # (a refusal with no callback offered)
    assert r.end_call and ids(r) == ["refuse_close"]
    rec = call.record
    assert rec.outcome == Outcome.CALLBACK and rec.sub_outcome == "Future Follow Up"
    assert rec.fields["follow_up_on"] == (call.controller.today + timedelta(days=90)).isoformat()


@pytest.mark.parametrize("folder", ["v9", "live_sop", "v10_own"])
async def test_a_customer_who_refuses_the_offered_callback_gets_no_follow_up(tmp_path, folder):
    call = make(tmp_path, folder)
    call.start()
    await call.say("haan")
    r = await call.say("नहीं, रखो फोन")
    assert ids(r) == ["offer_callback_later"]
    r = await call.say("नहीं नहीं")
    assert r.end_call and call.record.sub_outcome == "Not Interested" and "follow_up_on" not in call.record.fields


@pytest.mark.parametrize("said", ["नहीं नहीं, मत कीजिए please", "मत करना call", "please नहीं"])
async def test_mat_kijiye_after_the_callback_offer_is_do_not_call(tmp_path, said):
    call = make(tmp_path, "v10_own")
    call.start()
    await call.say("haan")
    r = await call.say("नहीं, रखो फोन")
    assert ids(r) == ["offer_callback_later"]
    r = await call.say(said)
    assert ids(r) == ["dnc_close"] and call.record.outcome == Outcome.DO_NOT_CALL and "follow_up_on" not in call.record.fields


@pytest.mark.parametrize("folder", ["v9", "live_sop", "v10_own_rohit"])
async def test_already_installed_asks_the_company_once_keeps_it_and_says_goodbye(tmp_path, folder):
    call = make(tmp_path, folder)
    call.start()
    await call.say("haan")
    r = await call.say("मैंने पहले ही solar लगवा लिया है")
    assert ids(r) == ["ask_competitor"] and not r.end_call and call.record.sub_outcome == "Already Installed"
    r = await call.say("Tata Power से लगवाया था")
    assert ids(r) == ["goodbye"] and r.end_call and call.record.fields["competitor"] == "Tata Power से लगवाया था"
    assert call.record.outcome == Outcome.NOT_QUALIFIED and call.record.sub_outcome == "Already Installed"


async def test_already_installed_and_the_customer_would_rather_not_say(tmp_path):
    call = make(tmp_path)
    call.start()
    await call.say("haan")
    await call.say("मैंने पहले ही solar लगवा लिया है")
    r = await call.say("नहीं, बताना नहीं चाहता")
    assert ids(r) == ["goodbye"] and r.end_call and "competitor" not in call.record.fields and call.record.sub_outcome == "Already Installed"


async def test_no_pending_question_after_a_not_interested_rebuttal_in_the_newer_scripts(tmp_path):
    call = make(tmp_path, "v10_own")
    call.start()
    for said in ("haan", "haan", "haan", "haan"):
        await call.say(said)
    r = call.controller._on_objection("bill", "not_interested", "normal")  # (what a not-interested objection at the bill question gets)
    assert not r.end_call and any(u.line_id.startswith("rebuttal") for u in r.utterances) and not any(u.line_id.startswith("ask_") for u in r.utterances)
