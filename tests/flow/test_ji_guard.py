"""Pari says "जी" too much (30% of her lines against 9% of human agents'). A guard for every script: an acknowledgement never adds a second "जी" to a reply,
and never follows a reply that already said one. (The question lines themselves are the content's to cut.)"""
import copy
import random

import yaml

from voice_agent.flow.controller import Controller, Reply, Utterance, guard_ji, has_ji
from voice_agent.flow.record import CallRecord
from voice_agent.lines import LineLibrary, content_path
from voice_agent.textsim import TextCall, offline_interpret


def u(line_id, text):
    return Utterance(line_id, text, "warm", None)


def test_ji_is_found_as_a_word_only():
    assert has_ji("जी, ठीक है") and has_ji("ठीक है जी।") and has_ji("ji haan") and has_ji("आप बताइए जी?")
    assert not has_ji("जीवन बीमा") and not has_ji("जीतना है") and not has_ji("बढ़िया")


def test_an_ack_with_ji_is_dropped_when_the_next_line_in_the_reply_already_says_ji():
    reply, said = guard_ji(Reply([u("ack_3", "जी, ठीक है"), u("ask_meter", "जी, meter किसके नाम पर है?")]), False)
    assert [x.line_id for x in reply.utterances] == ["ask_meter"] and said is True


def test_an_ack_with_ji_is_dropped_when_the_previous_reply_said_ji():
    reply, said = guard_ji(Reply([u("ack_3", "जी, ठीक है"), u("ask_meter", "meter किसके नाम पर है?")]), True)
    assert [x.line_id for x in reply.utterances] == ["ask_meter"] and said is False


def test_an_ack_without_ji_stays_and_a_question_is_never_dropped():
    reply, said = guard_ji(Reply([u("ack_4", "अच्छा"), u("ask_meter", "जी, meter किसके नाम पर है?")]), True)
    assert [x.line_id for x in reply.utterances] == ["ack_4", "ask_meter"] and said is True
    reply, said = guard_ji(Reply([u("ask_meter", "जी, meter किसके नाम पर है?")]), True)
    assert len(reply.utterances) == 1  # (a fixed line: the content's to cut)
    reply, _ = guard_ji(Reply([u("rebuttal_price", "जी, समझ सकती हूँ।"), u("ask_meter", "जी, meter किसके नाम पर है?")]), False)
    assert len(reply.utterances) == 2  # (answers and rebuttals are never dropped by it)


def test_an_echo_ack_counts_as_an_ack():
    reply, _ = guard_ji(Reply([u("ack_bill", "जी, तो तीन हज़ार के करीब आता है."), u("ask_meter", "जी, meter किसके नाम पर है?")]), False)
    assert [x.line_id for x in reply.utterances] == ["ask_meter"]


async def test_in_a_call_whose_acks_all_say_ji_no_two_replies_in_a_row_get_one_from_an_ack(tmp_path):
    data = yaml.safe_load(content_path().read_text(encoding="utf-8"))
    for e in data["lines"]:
        if e["id"].startswith("ack_") and "{" not in str(e["text"]):
            e["text"] = {"normal": ["जी, ठीक है"]}
    lines = LineLibrary.from_data(copy.deepcopy(data), "t", tmp_path)
    call = TextCall("Pankaj", lines, offline_interpret, rng=random.Random(3))
    call.controller.ack_rate = 1.0
    call.start()
    previous_ji, said = False, []
    for text in ["haan", "haan", "haan", "haan", "3000", "mere naam par", "lanter 400 sqft", "independent house", "pune 411038"]:
        r = await call.say(text)
        ack_ji = [x.line_id for x in r.utterances if x.line_id.startswith("ack_") and has_ji(x.text)]
        assert not (ack_ji and previous_ji), (text, [x.text for x in r.utterances])
        assert not (ack_ji and any(has_ji(x.text) for x in r.utterances if not x.line_id.startswith("ack_"))), text
        previous_ji = any(has_ji(x.text) for x in r.utterances)
        said.append([x.line_id for x in r.utterances])
    assert any(i.startswith("ack_") for turn in said for i in turn)  # (acks do still play, when they do not repeat the "जी")
