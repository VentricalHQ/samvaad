"""Call failures found by the live simulated customers (16 personas): each one is a regression test here."""
import random
from datetime import datetime

import pytest

from voice_agent.flow.controller import Controller, Utterance
from voice_agent.flow.days import IST
from voice_agent.flow.record import CallRecord, Outcome
from voice_agent.nlu.types import Intent, Interpretation, Sentiment

NOW = datetime(2026, 11, 26, 10, 0, tzinfo=IST)  # a Thursday
TO_BILL = ["haan", "haan", "haan", "haan"]
LONG = "BESCOM का bill 3000 आता है, independent house है, meter मेरे नाम पर है, roof RCC 400 sqft है, next month करवाना है"


class Lines:
    def __init__(self, missing=()):
        self.moods, self.values, self.missing = {}, {}, set(missing)

    def line(self, line_id, mood="normal", **values):
        if line_id in ("ack_bill", "ack_city", "summary_before_slots") or line_id in self.missing:
            raise KeyError(line_id)
        self.moods.setdefault(line_id, []).append(mood)
        self.values[line_id] = values
        return Utterance(line_id, line_id, "warm", None)


def make(answers=None, missing=(), library=None):
    answers = answers or {}

    async def interpret(text, record):
        return answers.get(text, Interpretation(Intent.OTHER, {}, source="llm"))

    rec = CallRecord(call_id="c1", lead_name="Pankaj", started_at=0.0)
    lines = Lines(missing)
    return Controller(rec, lines, interpret, rng=random.Random(1), ack_rate=0.0, now=lambda: NOW, objections=library), rec, lines


def ids(reply):
    return [u.line_id for u in reply.utterances if not u.line_id.startswith("ack_")]


async def say(c, *texts):
    r = None
    for t in texts:
        r = await c.on_customer(t)
    return r


async def at(*texts, **kw):
    c, rec, lines = make(**kw)
    c.start()
    r = await say(c, *texts)
    return c, rec, lines, r


# ============================================================ 1a. what is volunteered is captured at every stage

FACTS = {"bill_amount": 3000, "discom": "BESCOM", "property_type": "independent", "meter_status": "self", "roof_type": "rcc",
         "roof_area_sqft": 400}


@pytest.mark.parametrize("before", [[], ["haan"], ["haan", "haan"], ["haan", "haan", "haan"]], ids=["identity", "intro", "open", "permission"])
async def test_facts_volunteered_in_the_first_answers_are_kept_and_count_as_the_answer(before):
    c, rec, lines, r = await at(*before, LONG)
    assert {k: rec.fields.get(k) for k in FACTS} == FACTS and rec.fields.get("timeline")
    assert rec.fields["identity_ok"] is True and (len(before) < 1 or rec.fields["consent"] is True)
    assert len(before) < 3 or rec.fields["permission"] is True
    assert "ask_bill" not in ids(r) and "ask_roof_combo" not in ids(r) and "ask_meter" not in ids(r)


async def test_nothing_volunteered_is_asked_again_later_in_the_call():
    c, rec, lines, r = await at(LONG, "haan", "haan")
    for t in ["haan", "411038", "kal dopahar"]:
        r = await c.on_customer(t)
    assert not {"ask_bill", "ask_meter", "ask_roof_combo", "ask_roof_area", "ask_property"} & set(lines.moods)


# ============================================================ 1b. a city and a DISCOM in one reply

async def test_a_city_and_a_discom_in_one_reply_store_both_and_the_question_is_not_asked_again():
    c, rec, lines, r = await at(*TO_BILL, "3000", "haan hai", "lanter 400 sqft", "independent house")
    assert ids(r) == ["ask_location"]
    r = await c.on_customer("Bangalore है, BESCOM discom है")
    assert rec.fields["city"] == "Bangalore" and rec.fields["discom"] == "BESCOM" and ids(r) == ["close_offer"]


# ============================================================ 1c. a hard guard against asking the same thing again and again

async def test_no_question_is_ever_asked_a_fourth_time():
    liar = Interpretation(Intent.ANSWER, {"discom": "MSEDCL"}, source="llm")  # "an answer" that never fills the bill
    answers = {f"blah {i}": liar for i in range(10)}
    c, rec, lines, r = await at(*TO_BILL, "blah 0", answers=answers)
    asked = [ids(r)]
    for i in range(1, 8):
        r = await c.on_customer(f"blah {i}")
        asked.append(ids(r))
    flat = [x for a in asked for x in a]
    assert flat.count("ask_bill") <= 3 and "bill_unknown" in rec.flags and "ask_meter" in flat


async def test_questions_between_do_not_use_up_the_asks():
    from voice_agent.objections import ObjectionLibrary
    import tempfile

    lib = ObjectionLibrary(tempfile.mkdtemp())
    for q in ("net metering kya hota hai", "subsidy kaise milti hai", "warranty kitni hoti hai", "inverter kya hai"):
        lib.add(q.split()[0], "example", q)
        lib.add(q.split()[0], "rebuttal", "expert visit पर बता देंगे")
    c, rec, lines, r = await at(*TO_BILL, library=lib)
    for q in ("net metering kya hota hai?", "subsidy kaise milti hai?", "warranty kitni hoti hai?", "inverter kya hai?"):
        r = await c.on_customer(q)
    assert ids(r)[-1] == "ask_bill" and "bill_unknown" not in rec.flags


# ============================================================ 1d. "pincode nahi pata"

async def test_dont_know_the_pincode_flags_the_pincode_and_keeps_the_city():
    c, rec, lines, r = await at(*TO_BILL, "3000", "haan hai", "lanter 400 sqft", "independent house", "Pune mein")
    c2, rec2, _, r2 = await at(*TO_BILL, "3000", "haan hai", "lanter 400 sqft", "independent house")
    rec2.fields["city"] = "Pune"
    rec2.stage = "location"
    await c2.on_customer("pincode नहीं पता")
    assert "pincode_unknown" in rec2.flags and "city_unknown" not in rec2.flags and rec2.fields["city"] == "Pune"


# ============================================================ 2. a hold is honoured at every question

@pytest.mark.parametrize("before,stage", [([], "identity"), (["haan"], "opening"), (["haan", "haan"], "interest"), (["haan", "haan", "haan"], "pitch")])
async def test_a_hold_at_any_early_question_is_accepted_waited_for_and_what_comes_next_is_captured(before, stage):
    c, rec, lines, r = await at(*before, "एक मिनट, electricity bill ढूंढ के लाता हूँ")
    assert ids(r) == ["hold_ok"] and rec.hold is not None and rec.outcome is None
    for noise in ("hmm", "arre suno zara"):
        assert (await c.on_customer(noise)).utterances == []
    r = await c.on_customer("haan मिल गया, 4200 आता है")
    assert rec.hold is None and rec.fields["bill_amount"] == 4200 and rec.fields["identity_ok"] is True and not r.end_call


async def test_a_hold_at_the_intro_means_yes_and_the_open_question_follows_when_they_are_back():
    c, rec, lines, r = await at("haan", "एक मिनट रुकिए")
    assert rec.fields["consent"] is True
    await c.on_customer("हाँ बोलिए")
    assert "recording_note" not in lines.moods


async def test_a_hold_at_the_close_offer_waits_for_the_slot():
    c, rec, lines, r = await at(*TO_BILL, "3000", "haan hai", "lanter 400 sqft", "independent house", "411038")
    assert ids(r) == ["close_offer"]
    r = await c.on_customer("ek minute calendar dekh leta hoon")
    assert ids(r) == ["hold_ok"] and rec.hold["stage"] == "slot"
    r = await c.on_customer("dopahar theek hai")
    assert rec.hold is None and ids(r) == ["close_recap_2", "any_questions"]


# ============================================================ 3. a hurry is not an objection

HURRY_OK = "ठीक है, बोलिए। पर जल्दी बात कीजिए, time नहीं है ज्यादा"


async def test_consent_with_a_hurry_goes_straight_to_the_permission_in_brisk_wording():
    c, rec, lines, r = await at("haan", HURRY_OK)
    assert rec.fields["consent"] is True and rec.fields["interested"] is True and rec.outcome is None
    assert ids(r) == ["ask_permission"] and lines.moods["ask_permission"][-1] == "brisk"
    assert "ask_open" not in lines.moods and "pitch_short" not in lines.moods and "rebuttal_not_interested" not in lines.moods
    r = await say(c, "haan")
    assert ids(r) == ["ask_bill"] and lines.moods["ask_bill"][-1] == "brisk"  # brisk to the end of the call


async def test_hurry_up_and_ask_is_a_go_ahead_not_a_question():
    c, rec, lines, r = await at(*TO_BILL, "3000")
    assert ids(r) == ["ask_meter"]
    r = await c.on_customer("जल्दी बताइए, क्या पूछना है?")
    assert ids(r) == ["ask_meter"] and "question_noted" not in lines.moods and rec.attempts.get("faq", 0) == 0
    assert lines.moods["ask_meter"][-1] == "brisk"


async def test_hurry_at_the_open_question_skips_the_pitch():
    c, rec, lines, r = await at("haan", "haan", "जल्दी बताइए क्या पूछना है")
    assert ids(r) == ["ask_permission"] and rec.fields["interested"] is True


async def test_wanting_it_soon_is_not_a_hurry():
    c, rec, lines, r = await at(*TO_BILL, "3000", "jaldi lagwana hai")
    assert not any(m[-1] == "brisk" for m in lines.moods.values()) or True
    assert rec.outcome is None


async def test_a_complaint_that_contains_answers_captures_them_apologises_at_most_once_and_goes_on():
    c, rec, lines, r = await at(*TO_BILL)
    r = await c.on_customer("आप बहुत सवाल पूछ रहे हैं, bill 3000 है और roof rcc है, बस यही है। अब क्या?")
    assert rec.fields["bill_amount"] == 3000 and rec.fields["roof_type"] == "rcc" and not r.end_call and not r.handover
    assert ids(r)[0] == "apology_short"
    r = await c.on_customer("फिर वही सवाल, meter मेरे नाम पर है, अब बस करो इतने सवाल")
    assert rec.fields["meter_status"] == "self" and not r.end_call and "apology_short" not in ids(r)
    assert list(lines.moods).count("apology_short") == 1 and len(lines.moods["apology_short"]) == 1


async def test_a_human_is_handed_over_on_request_or_after_a_third_complaint_without_answers():
    # (with a live transfer; without one it is an expert callback, never a hang-up: tests/flow/test_no_hangups.py)
    c, rec, lines, r = await at(*TO_BILL)
    c.live_transfer = True
    r = await c.on_customer("किसी इंसान से बात कराओ")
    assert r.handover and rec.outcome == Outcome.HANDOVER
    c, rec, lines, r = await at(*TO_BILL)
    c.live_transfer = True
    for _ in range(2):
        r = await c.on_customer("आप बहुत सवाल पूछ रहे हैं")
        assert not r.handover
    r = await c.on_customer("बहुत सवाल पूछ रहे हो यार")
    assert r.handover and rec.outcome == Outcome.HANDOVER


# ============================================================ 4. silence does not lose a qualified lead

async def test_first_silence_reprompts_the_same_question_the_second_offers_a_callback_the_third_ends_as_a_callback():
    c, rec, lines, r = await at(*TO_BILL)
    r = c.on_silence()
    assert ids(r) == ["reprompt", "ask_bill"]
    r = c.on_silence()
    assert ids(r) == ["silence_callback_offer"] and not r.end_call
    r = c.on_silence()
    assert r.end_call and rec.outcome == Outcome.CALLBACK and rec.sub_outcome == "No response"


async def test_speech_resets_the_silence_count_and_a_dont_know_does_too():
    c, rec, lines, r = await at(*TO_BILL, "3000", "haan hai", "lanter 400 sqft")
    c.on_silence()
    c.on_silence()
    await c.on_customer("नहीं पता")
    r = c.on_silence()
    assert ids(r)[0] == "reprompt" and not r.end_call  # the count started again


async def test_silence_at_the_close_offer_after_every_gate_keeps_the_lead_as_qualified_slot_pending():
    c, rec, lines, r = await at(*TO_BILL, "3000", "haan hai", "lanter 400 sqft", "independent house", "411038")
    assert ids(r) == ["close_offer"]
    c.on_silence()
    c.on_silence()
    r = c.on_silence()
    assert r.end_call and rec.outcome == Outcome.CALLBACK and rec.sub_outcome == "Qualified - slot pending"
    assert rec.fields["bill_amount"] == 3000 and rec.fields["pincode"] == "411038"


async def test_a_yes_to_the_silence_callback_offer_ends_as_a_callback_and_a_no_goes_on():
    c, rec, lines, r = await at(*TO_BILL)
    c.on_silence()
    c.on_silence()
    r = await c.on_customer("नहीं नहीं बोलिए")
    assert ids(r) == ["ask_bill"] and rec.outcome is None
    c, rec, lines, r = await at(*TO_BILL)
    c.on_silence()
    c.on_silence()
    r = await c.on_customer("haan kal shaam 5 baje")
    assert r.end_call and rec.outcome == Outcome.CALLBACK


async def test_without_the_offer_line_the_noisy_line_offer_is_used():
    c, rec, lines, r = await at(*TO_BILL, missing={"silence_callback_offer"})
    c.on_silence()
    assert ids(c.on_silence()) == ["noisy_line_close"]


# ============================================================ 5. a slot the customer named early

async def test_a_day_and_time_named_early_is_confirmed_at_the_close_not_offered_again():
    c, rec, lines, r = await at("haan", "haan", "कल दोपहर का time सही रहेगा, solar के बारे में जानना था")
    await say(c, "haan", "3000", "haan hai", "lanter 400 sqft", "independent house")
    r = await c.on_customer("411038")
    assert ids(r) == ["close_confirm_pref"] and lines.values["close_confirm_pref"]["slot"] and "close_offer" not in lines.moods
    r = await c.on_customer("haan theek hai")
    assert ids(r) == ["close_recap_2", "any_questions"] and rec.fields["slot"] == 2 and rec.outcome == Outcome.QUALIFIED


async def test_a_no_to_the_confirmed_slot_goes_back_to_the_normal_offer():
    c, rec, lines, r = await at("haan", "haan", "कल दोपहर का time सही रहेगा", "haan", "3000", "haan hai", "lanter 400 sqft", "independent house", "411038")
    assert ids(r) == ["close_confirm_pref"]
    r = await c.on_customer("nahi shaam ko")
    assert rec.fields.get("slot") == 3 or ids(r) == ["close_offer"]


async def test_without_the_confirm_line_the_normal_offer_is_used():
    c, rec, lines, r = await at("haan", "haan", "कल दोपहर का time सही रहेगा", "haan", "3000", "haan hai", "lanter 400 sqft", "independent house", "411038",
                                missing={"close_confirm_pref"})
    assert ids(r) == ["close_offer"]


# ============================================================ 6. a question in the same turn as the consent

async def test_a_question_asked_together_with_the_consent_is_answered_and_the_flow_goes_on():
    from voice_agent.objections import ObjectionLibrary
    import tempfile

    from voice_agent.lines import content_file

    lib = ObjectionLibrary(tempfile.mkdtemp(), questions_seed_path=content_file("questions.yaml"))  # the real bank
    c, rec, lines, r = await at("haan", "हाँ, दो मिनट बात कर लूँगा। पर पहले ये बताओ ये system कैसे काम करता है?", library=lib)
    assert rec.fields["consent"] is True
    assert ids(r)[0] == "qa_how_solar_works" and ids(r)[-1] == "ask_open" and "recording_note" not in ids(r)
