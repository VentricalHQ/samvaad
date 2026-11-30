"""The writer's moments and manners, replayed on Ashwin's call 20261127-120914-bda2 (script 10.4.0): the writer only at the price/cost turns, no "समझ सकती हूँ" opener, no repeated content, no third repeat of one ask."""
import asyncio
import json
from pathlib import Path
from types import SimpleNamespace

import pytest

from voice_agent.flow.controller import Utterance
from voice_agent.flow.record import CallRecord, Turn
from voice_agent.nlu.responder import load_fact_sheet
from voice_agent.personas import load_persona
from voice_agent.reply_writer.checks import check_reply, fact_repeat_problems, opener_problems
from voice_agent.samvad_writer import SamvadWriter, ask_streak, is_clarification, writer_may_write

BDA2 = Path(__file__).resolve().parents[2] / "data" / "calls_pod" / "20261127-120914-bda2.json"
FACTS = load_fact_sheet()


def replay(model):
    """Call the writer at every customer turn of bda2 with the turns so far and the bot's next utterances as the moves; returns [(customer turn index, spoken text or None, writer meta)]."""
    full = CallRecord.from_dict(json.loads(BDA2.read_text(encoding="utf-8")))
    writer = SamvadWriter(model, load_persona("pari"), FACTS, timeout_s=3.0, index=SimpleNamespace(similar=lambda *a: []))
    out, spoken = [], []
    for k, t in enumerate(full.turns):
        if t.speaker != "customer":
            continue
        nxt = []
        for b in full.turns[k + 1:]:
            if b.speaker == "customer":
                break
            nxt += [x for x in (b.line_id or "").replace("gen:", "").split("+") if x]
        if not nxt:
            continue
        rec = CallRecord(call_id="r", lead_name="x", started_at=0.0, fields=dict(full.fields))
        rec.turns = [Turn(**{**x.__dict__}) for x in full.turns[:k + 1]]
        for x in spoken:  # what this replay has said so far (the writer's own earlier replies)
            rec.turns.append(Turn("bot", x, 0.0, line_id="gen:x", generated=True))
        moves = [Utterance(i, f"[{i}] कब तक लगवाने का सोच रहे हैं?" if i.startswith("ask_") else f"[{i}]", "warm", None) for i in nxt]
        text = asyncio.run(writer.write(moves, rec, topic=(t.detected or "").replace("qa:", "") or None))
        if text:
            spoken.append(text)
        out.append((k, text, writer.last_meta))
    return out


@pytest.mark.skipif(not BDA2.is_file(), reason="Ashwin's call record is not on this machine")
def test_replay_of_bda2_the_writer_is_asked_only_at_the_price_turns_and_never_opens_with_the_empathy_phrase():
    calls = []

    def bda2_model(messages):  # what the writer did in the call: empathy opener and the survey/estimate content every time
        calls.append(messages)
        return json.dumps({"reply": "समझ सकती हूँ। consultant घर का survey करके estimate बताएँगे, पहली free visit में सब साफ़ हो जाएगा।"}, ensure_ascii=False)

    result = replay(bda2_model)
    asked = [k for k, text, meta in result if meta["reason"] is None or not str(meta["reason"]).startswith("skipped")]
    assert asked == [8, 10], asked  # only the cost question and the price objection: not the answers, "dont_know", the slot talk or the confused "bill मतलब?" turns
    assert len(calls) == 2
    spoken = [(k, text) for k, text, _ in result if text]
    assert [k for k, _ in spoken] == [8]  # the first reply has its empathy opener cut and is spoken; the second (turn 10) says the same survey/estimate content again: refused, the script's line
    assert spoken[0][1].startswith("consultant घर का survey")
    reasons = {k: meta["reason"] for k, _, meta in result}
    assert "repeat:fact" in reasons[10] and all(r.startswith("skipped") for k, r in reasons.items() if k not in (8, 10))
    assert [text for _, text, _ in result if text and text.lstrip().startswith(("समझ सकती", "समझ रही"))] == []  # zero "समझ सकती हूँ" openers


@pytest.mark.skipif(not BDA2.is_file(), reason="Ashwin's call record is not on this machine")
def test_replay_of_bda2_a_model_that_varies_is_accepted_once_and_the_same_content_in_other_words_is_refused():
    replies = iter(["जी, cost का अंदाज़ा घर देखकर ही लग पाता है, consultant visit में बता देंगे। तो solar कब तक लगवाने का सोच रहे हैं?",
                    "बिल्कुल, पहले survey होगा, फिर quotation भी मिलेगा, और visit में सब साफ़ होगा। तो solar कब तक लगवाने का सोच रहे हैं?"])
    result = replay(lambda m: json.dumps({"reply": next(replies)}, ensure_ascii=False))
    asked = [r for r in result if not str(r[2]["reason"]).startswith("skipped")]
    first, second = asked[0], asked[1]
    assert first[0] == 8 and first[1] and not first[1].startswith("समझ")  # the first answer is spoken
    assert second[0] == 10 and second[1] is None and "repeat:fact" in second[2]["reason"]  # the same survey/estimate/quotation content in new words is refused: the script's line


def test_the_clarification_about_the_bots_own_words_is_not_a_writer_moment():
    for text in ("अ bill मतलब?", "आपने मुझसे पहले bill का size पूछा तो वो क्या है?", "पहले आप मेरे question का जवाब तो दीजिए।", "अरे आप bill का क्या पूछ रही हैं", "समझा नहीं बेटा"):
        assert is_clarification(text), text
    for text in ("visit तो रख दीजिए लेकिन कुछ estimate cost बता सकते हैं मुझे", "सब यही बोलते हैं", "ये तो बहुत महँगा है", "subsidy कितनी मिलेगी"):
        assert not is_clarification(text), text
    assert writer_may_write("price") and writer_may_write("visit_free") and not writer_may_write("question") and not writer_may_write("answer") and not writer_may_write("dont_know")


def test_the_openers_and_the_empathy_phrase_rules():
    assert "opener:empathy_phrase" in opener_problems("समझ सकती हूँ। EMI के options हैं।") and "opener:empathy_phrase" in opener_problems("जी, मैं समझ रही हूँ, ठीक है।")
    assert opener_problems("बिल्कुल, EMI के options हैं।") == []
    assert "opener:second_empathy_phrase" in opener_problems("आपकी बात सही है, visit में बताएँगे।", ["जी, मैं समझ सकती हूँ आपको।"])
    assert "opener:same_as_earlier" in opener_problems("जी बिल्कुल, EMI के options हैं", ["जी बिल्कुल, EMI भी है"])
    assert opener_problems("पहले survey होगा", ["जी बिल्कुल, EMI भी है"]) == []


def test_the_fact_level_repeat_check_sees_paraphrases_and_a_visit_question_is_exempt():
    said = ["consultant घर का survey करके estimate बताएँगे, पहली free visit में सब साफ़ हो जाएगा।"]
    assert fact_repeat_problems("पहले survey होगा, फिर quotation भी मिलेगा।", said, "price")[0].startswith("repeat:fact:")
    assert fact_repeat_problems("EMI के options उपलब्ध हैं।", said, "price") == []
    assert fact_repeat_problems("दोनों visits free हैं और कोई commitment नहीं।", said, "visit_free") == []
    assert fact_repeat_problems("पहले survey होगा", [], "price") == []


def test_the_same_pending_ask_ends_at_most_two_bot_turns_in_a_row_and_the_writer_never_adds_a_third():
    def call(n):
        r = CallRecord(call_id="c", lead_name="x", started_at=0.0)
        for i in range(n):
            r.turns += [Turn("bot", "solar कब तक लगवाने का सोच रहे हैं?", 0.0, line_id="gen:price_deflect+ask_timeline" if i % 2 else "ask_timeline"), Turn("customer", "price क्या होगा", 0.0, intent="objection", detected="price")]
        return r

    assert ask_streak(call(1).turns, "ask_timeline") == 1 and ask_streak(call(2).turns, "ask_timeline") == 2 and ask_streak(call(2).turns, "ask_bill") == 0
    calls = []
    w = SamvadWriter(lambda m: calls.append(1) or "{}", load_persona("pari"), FACTS, index=SimpleNamespace(similar=lambda *a: []))
    text = asyncio.run(w.write([Utterance("ask_timeline", "solar कब तक लगवाने का सोच रहे हैं?", "warm", None)], call(2)))
    assert text is None and calls == [] and w.last_meta["reason"] == "skipped:ask_repeated"  # no writer call: the controller words the third ask itself


def test_the_empathy_opener_is_cut_from_a_reply_that_is_otherwise_fine_not_the_whole_reply_refused():
    from voice_agent.samvad_writer import strip_empathy_opener

    assert strip_empathy_opener("समझ सकती हूँ। installation के बाद after-sales service और regular maintenance मिलती है।") == "installation के बाद after-sales service और regular maintenance मिलती है।"
    assert strip_empathy_opener("जी, मैं समझ रही हूँ, आप चाहें तो free visit में पूछ सकते हैं।") == "आप चाहें तो free visit में पूछ सकते हैं।"
    assert strip_empathy_opener("बिल्कुल, visit में बता देंगे।") == "बिल्कुल, visit में बता देंगे।"
    assert strip_empathy_opener("समझ सकती हूँ।") == "समझ सकती हूँ।"  # nothing left: the checks refuse it


def test_a_model_that_opens_with_the_empathy_phrase_now_gets_its_good_reply_through():
    from voice_agent.nlu.responder import load_fact_sheet
    from voice_agent.flow.record import CallRecord, Turn

    rec = CallRecord(call_id="c", lead_name="x", started_at=0.0)
    rec.turns = [Turn("bot", "बिल कितना आता है?", 0.0), Turn("customer", "maintenance कौन करेगा", 1.0, intent="objection", detected="maintenance")]
    w = SamvadWriter(lambda m: json.dumps({"reply": "समझ सकती हूँ। installation के बाद after-sales service और regular maintenance मिलती है, जिसमें सफ़ाई और health checks शामिल हैं।"}, ensure_ascii=False),
                     load_persona("pari"), load_fact_sheet(), index=SimpleNamespace(similar=lambda *a: []))
    text = asyncio.run(w.write([Utterance("rebuttal_maintenance", "x", "warm", None)], rec))
    assert text and text.startswith("installation") and w.last_meta["source"] == "written" and not any(opener_problems(text))
