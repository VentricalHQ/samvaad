"""An approved library reply stands in for the built-in line of the moments it answers (hold, off-topic, already installed, tenant); locked lines never change."""
import copy

import pytest
import yaml

from frozen_content import content_file
from voice_agent.flow.controller import BANK_TYPE_OF_LINE, is_locked
from voice_agent.lines import LineLibrary
from voice_agent.nlu import parsers
from voice_agent.objections import ObjectionLibrary
from voice_agent.textsim import TextCall, offline_interpret

FOLDERS = ["live_sop", "v10_own"]  # the live SOP script and our own one


@pytest.fixture(autouse=True)
def _clean_parsers():
    parsers.set_library_examples([], [])
    yield
    parsers.set_library_examples([], [])


def ids(r):
    return [u.line_id for u in r.utterances if not u.line_id.startswith("ack_")]


def make(tmp_path, folder):
    data = yaml.safe_load(content_file(f"{folder}/lead_qualification.yaml").read_text(encoding="utf-8"))
    call = TextCall("Ashwin", LineLibrary.from_data(copy.deepcopy(data), "t", tmp_path), offline_interpret,
                    objections=ObjectionLibrary(tmp_path / "bank", questions_seed_path=content_file(f"{folder}/questions.yaml")))
    call.controller.live_transfer = False
    return call


async def started(call):
    call.start()
    r = None
    for said in ("haan", "haan", "haan", "haan"):
        r = await call.say(said)
    return r


def test_only_unlocked_lines_can_be_replaced_by_the_bank():
    assert BANK_TYPE_OF_LINE and not any(is_locked(line) for line in BANK_TYPE_OF_LINE)
    for locked in ("dnc_close", "faq_are_you_ai", "handover", "goodbye", "nq_close", "close_whatsapp"):
        assert locked not in BANK_TYPE_OF_LINE and is_locked(locked)


@pytest.mark.parametrize("folder", FOLDERS)
async def test_an_approved_already_installed_reply_is_said_instead_of_the_built_in_question(tmp_path, folder):
    call = make(tmp_path, folder)
    call.start()
    await call.say("haan")
    call.controller.objections.add("already_installed", "rebuttal", "अरे वाह, बढ़िया! किस company ने लगाया था, अगर बताना चाहें?")
    r = await call.say("मैंने पहले ही solar लगवा लिया है")
    assert ids(r) == ["rebuttal_already_installed"] and "किस company ने लगाया" in r.utterances[-1].text and not r.end_call
    r = await call.say("Tata Power से लगवाया था")
    assert r.end_call and call.record.fields["competitor"]  # the call goes on exactly as before


@pytest.mark.parametrize("folder", FOLDERS)
async def test_without_a_bank_reply_the_built_in_line_is_said_as_before(tmp_path, folder):
    call = make(tmp_path, folder)
    call.start()
    await call.say("haan")
    r = await call.say("मैंने पहले ही solar लगवा लिया है")
    assert ids(r) == ["ask_competitor"]


@pytest.mark.parametrize("folder", FOLDERS)
async def test_a_bank_reply_that_does_not_ask_cannot_replace_a_line_that_asks(tmp_path, folder):
    call = make(tmp_path, folder)
    call.start()
    await call.say("haan")
    call.controller.objections.add("already_installed", "rebuttal", "अरे वाह, बढ़िया।")  # no question: the call would stall
    r = await call.say("मैंने पहले ही solar लगवा लिया है")
    assert ids(r) == ["ask_competitor"]


@pytest.mark.parametrize("folder", FOLDERS)
async def test_an_approved_off_topic_reply_is_said_before_the_pending_question(tmp_path, folder):
    call = make(tmp_path, folder)
    asked = ids(await started(call))[-1]
    call.controller.objections.add("off_topic", "rebuttal", "माफ़ कीजिए, इस बारे में मैं कुछ नहीं बता सकती, बस solar की बात कर सकती हूँ।")
    r = await call.say("IPL में कौन जीतेगा?")
    assert ids(r)[0] == "rebuttal_off_topic" and ids(r)[-1] == asked and "IPL" not in r.utterances[0].text


@pytest.mark.parametrize("folder", FOLDERS)
async def test_the_locked_lines_ignore_the_bank(tmp_path, folder):
    call = make(tmp_path, folder)
    call.start()
    call.controller.objections.add("dnc", "rebuttal", "ठीक है, जैसा आप कहें, धन्यवाद।")
    r = await call.say("मुझे दोबारा call मत कीजिए")
    assert r.end_call and ids(r)[-1] == "dnc_close"  # the DNC wording stays the script's own
    assert "rebuttal_dnc" not in ids(r)


@pytest.mark.parametrize("folder", FOLDERS)
async def test_a_persona_rows_gender_slots_are_rendered_for_the_call(tmp_path, folder):
    call = make(tmp_path, folder)
    call.start()
    await call.say("haan")
    call.controller.objections.add("already_installed", "rebuttal", "अरे वाह! मैं जान {g:सकती|सकता} हूँ, किस company ने लगाया था?")
    r = await call.say("मैंने पहले ही solar लगवा लिया है")
    assert "{g:" not in r.utterances[-1].text and "सकती हूँ" in r.utterances[-1].text  # (the library view of this call is Pari's: feminine)


@pytest.mark.parametrize("folder", FOLDERS)
async def test_an_approved_hold_reply_is_said_when_the_customer_asks_for_a_moment(tmp_path, folder):
    call = make(tmp_path, folder)
    await started(call)
    call.controller.objections.add("hold", "rebuttal", "जी बिल्कुल, आराम से देख लीजिए, मैं यहीं हूँ।")
    r = await call.say("एक मिनट रुकिए, मैं देख के बताता हूँ")
    assert ids(r) == ["rebuttal_hold"] and call.record.hold is not None
