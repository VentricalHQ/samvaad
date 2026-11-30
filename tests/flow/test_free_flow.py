"""The call as a conversation: identity, intro, one open question, permission, required items by topic, assumptive close."""
import random

import pytest

from voice_agent.flow.controller import NO_ACK_STAGES, OPTIONAL_STAGES, STAGES, Controller, Utterance, is_locked
from voice_agent.flow.record import CallRecord, Outcome
from voice_agent.nlu.types import Intent, Interpretation

OPEN = "haan ghar ke liye solar dekh raha hoon"
TO_PERMISSION = ["haan", "haan", OPEN]  # identity, intro, the open question


class Lines:
    IDS = ["ack_1", "ack_2", "ack_short_1"]

    def __init__(self, missing=()):
        self.moods, self.missing = {}, set(missing)

    def line(self, line_id, mood="normal", **values):
        if line_id in self.missing or line_id in ("ack_bill", "ack_city", "summary_before_slots"):
            raise KeyError(line_id)
        self.moods.setdefault(line_id, []).append(mood)
        return Utterance(line_id, line_id, "warm", None)

    def pool(self, prefix):
        return sorted(i for i in self.IDS if i.startswith(prefix))


def make(answers=None, missing=(), ack_rate=0.0):
    answers = answers or {}

    async def interpret(text, record):
        return answers.get(text, Interpretation(Intent.OTHER, {}, source="llm"))

    rec = CallRecord(call_id="c1", lead_name="Pankaj", started_at=0.0)
    lines = Lines(missing)
    return Controller(rec, lines, interpret, rng=random.Random(1), ack_rate=ack_rate), rec, lines


def raw_ids(reply):
    return [u.line_id for u in reply.utterances]


def ids(reply):  # without the pooled "achha"s: whether one plays is a dice roll the ack tests control
    return [i for i in raw_ids(reply) if not i.startswith("ack_")]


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


# ============================================================ identity and intro

def test_the_call_starts_with_the_identity_question_and_the_stage_list_follows_the_new_flow():
    c, rec, lines = make()
    assert ids(c.start()) == ["greet_identity"] and rec.stage == "identity"
    assert STAGES[:3] == ["identity", "opening", "interest"] and STAGES.index("location") < STAGES.index("name_match")
    assert OPTIONAL_STAGES == ("name_match", "discom", "timeline", "finance")


@pytest.mark.parametrize("text", ["haan", "haan boliye", "boliye", "ji main hi hoon", "kaun?", "hello"])
async def test_yes_boliye_or_who_is_it_goes_to_the_intro(text):
    c, rec, lines, r = await at(text)
    assert ids(r) == ["intro"] and rec.fields["identity_ok"] is True and rec.stage == "opening"


async def test_a_wrong_person_is_asked_who_is_speaking_then_an_explicit_wrong_number_ends_it():
    c, rec, lines, r = await at("nahi")
    assert ids(r) == ["ask_who_speaking"] and rec.stage == "identity" and rec.outcome is None
    r = await c.on_customer("yeh galat number hai")
    assert ids(r) == ["wrong_number_close"] and r.end_call and rec.outcome == Outcome.WRONG_NUMBER


async def test_the_second_try_at_the_name_can_succeed():
    c, rec, lines, r = await at("nahi", "haan boliye")
    assert ids(r) == ["identity_other_ok"] and rec.fields["spoke_with"] == "other"


async def test_busy_at_the_identity_question_is_a_callback_and_dnc_still_ends():
    c, rec, lines, r = await at("abhi busy hoon, baad mein call karna")
    assert rec.stage == "callback_time" or rec.outcome == Outcome.CALLBACK
    c, rec, lines, r = await at("call mat karo")
    assert rec.outcome == Outcome.DO_NOT_CALL


async def test_the_open_question_follows_the_consent_with_no_recording_note():
    c, rec, lines, r = await at("haan", "haan")
    assert ids(r) == ["ask_open"] and rec.stage == "interest"


# ============================================================ the open question, the pitch, the permission

async def test_a_talkative_answer_to_the_open_question_is_the_interest_and_moves_to_the_pitch_and_permission():
    c, rec, lines, r = await at("haan", "haan", OPEN)
    assert ids(r) == ["pitch_short", "ask_permission"] and rec.fields["interested"] is True and rec.stage == "pitch"
    assert rec.fields["interest_note"] == OPEN


async def test_a_bare_filler_at_the_open_question_goes_on_to_the_pitch_it_is_not_asked_again():
    c, rec, lines, r = await at("haan", "haan", "hmm")
    assert ids(r) == ["pitch_short", "ask_permission"] and rec.stage == "pitch"


async def test_everything_volunteered_in_the_open_answer_is_kept():
    c, rec, lines, r = await at("haan", "haan", "ghar ke liye solar chahiye, bill 3000 aata hai, Pune mein rehte hain, MSEDCL hai")
    assert rec.fields["bill_amount"] == 3000 and rec.fields["discom"] == "MSEDCL" and rec.fields["city"] == "Pune"
    assert ids(r) == ["pitch_short", "ask_permission"]  # the permission comes before any item, even with the answers already in


async def test_the_permission_replaces_the_early_visit_question():
    c, rec, lines, r = await at(*TO_PERMISSION, "haan")
    assert rec.fields["permission"] is True and ids(r) == ["ask_bill"]
    assert "ask_visit_ok" not in [u for l in lines.moods for u in [l]]


async def test_a_no_to_the_permission_is_an_objection_and_the_question_is_asked_again():
    c, rec, lines, r = await at(*TO_PERMISSION, "nahi nahi")
    assert ids(r)[0] == "rebuttal_not_interested" and ids(r)[-1] == "ask_permission" and not r.end_call
    c, rec, lines, r = await at(*TO_PERMISSION, "nahi nahi rehne do")  # "रहने दो" is a refusal to talk: a polite close, never another question
    assert r.end_call and rec.sub_outcome == "Not Interested" and ids(r)[-1] != "ask_permission"


async def test_a_worry_at_the_open_question_gets_the_rebuttal_and_the_call_moves_on_to_the_pitch():
    answers = {"solar toh bahut mehenga hota hai": Interpretation(Intent.OBJECTION, {"objection_type": "price"}, source="llm")}
    c, rec, lines, r = await at("haan", "haan", "solar toh bahut mehenga hota hai", answers=answers)
    assert ids(r) == ["rebuttal_price", "pitch_short", "ask_permission"] and rec.fields["interested"] is True


# ============================================================ the required items, by topic

async def test_without_a_topic_the_sop_order_is_used():
    c, rec, lines, r = await at(*TO_PERMISSION, "haan")
    assert ids(r) == ["ask_bill"]
    r = await c.on_customer("3000")
    assert ids(r) == ["ask_meter"]


async def test_the_next_item_is_the_one_closest_to_what_the_customer_talked_about():
    c, rec, lines, r = await at("haan", "haan", "chhat khaali padi hai wahan solar lagwana hai", "haan")
    assert ids(r) == ["ask_roof_combo"] and rec.stage == "roof_type"


async def test_talk_about_the_meter_asks_the_meter_first():
    c, rec, lines, r = await at("haan", "haan", "mere ghar ka meter purana hai solar lagwana hai", "haan")
    assert ids(r) == ["ask_meter"]


async def test_the_roof_type_and_size_are_asked_together_when_neither_is_known_and_either_part_answers():
    c, rec, lines, r = await at(*TO_PERMISSION, "haan", "3000", "haan self")
    assert ids(r) == ["ask_roof_combo"]
    r = await c.on_customer("lanter hai")
    assert ids(r) == ["ask_roof_area"] and rec.fields["roof_type"] == "rcc"


async def test_the_roof_combo_answered_in_one_go_moves_on():
    c, rec, lines, r = await at(*TO_PERMISSION, "haan", "3000", "haan self", "lanter hai, 400 sqft")
    assert rec.fields["roof_type"] == "rcc" and rec.fields["roof_area_sqft"] == 400 and ids(r) == ["say_back_roof_size", "ask_property"]


async def test_a_known_roof_type_is_not_asked_as_a_combo():
    c, rec, lines, r = await at("haan", "haan", "lanter wali chhat hai, solar lagwana hai", "haan")  # the roof is what they talked about
    assert ids(r) == ["ask_roof_area"]


# ============================================================ optional items are never asked

async def test_discom_timeline_and_loan_are_never_asked_and_the_visit_is_offered_straight_after_the_required_items():
    c, rec, lines, r = await at(*TO_PERMISSION, "haan", "3000", "haan self", "lanter hai, 400 sqft", "independent house", "411038")
    assert ids(r) == ["close_offer"] and rec.stage == "slot"
    asked = {l for l in lines.moods}
    assert not asked & {"ask_discom", "ask_discom_city", "ask_timeline", "ask_finance", "ask_name_match", "ask_house_name"}


async def test_a_volunteered_discom_and_timeline_are_kept_and_the_stages_stay_unfilled_otherwise():
    c, rec, lines, r = await at("haan", "haan", "solar chahiye, is mahine tak lagwana hai, MSEDCL hai", "haan")
    assert rec.fields["discom"] == "MSEDCL" and "timeline" in rec.fields


async def test_name_match_is_asked_only_when_the_meter_is_in_someone_elses_name():
    c, rec, lines, r = await at(*TO_PERMISSION, "haan", "3000", "meter papa ke naam par hai", "lanter hai, 400 sqft",
                                "independent house", "411038")
    assert ids(r)[-1] in ("ask_name_match", "ask_house_name")
    r = await c.on_customer("haan mere papa ke hi naam")
    assert ids(r)[-1] == "close_offer"


async def test_the_loan_question_is_asked_only_after_price_came_up():
    answers = {"mehenga lagta hai": Interpretation(Intent.OBJECTION, {"objection_type": "price"}, source="llm")}
    c, rec, lines, r = await at(*TO_PERMISSION, "haan", "mehenga lagta hai", answers=answers)
    await say(c, "3000", "haan self", "lanter hai, 400 sqft", "independent house", "411038")
    assert "ask_finance" in lines.moods


# ============================================================ the close, the acks and the fillers

async def test_the_summary_then_the_assumptive_close_offer_and_the_booking():
    c, rec, lines, r = await at(*TO_PERMISSION, "haan", "3000", "haan self", "lanter hai, 400 sqft", "independent house", "411038")
    assert ids(r) == ["close_offer"]  # (the summary line is not in this fake library)
    r = await c.on_customer("dopahar")
    assert ids(r) == ["close_recap_2", "any_questions"] and rec.outcome == Outcome.QUALIFIED


async def test_visit_not_wanted_at_the_close_offer_goes_to_the_objection_policy():
    c, rec, lines, r = await at(*TO_PERMISSION, "haan", "3000", "haan self", "lanter hai, 400 sqft", "independent house", "411038")
    r = await c.on_customer("nahi visit nahi chahiye")
    assert ids(r)[0] == "rebuttal_not_interested" and ids(r)[-1] == "close_offer" and not r.end_call


def test_the_default_pooled_ack_rate_is_lower():
    c = Controller(CallRecord("c", "P", 0.0), Lines(), None)
    assert c.ack_rate == 0.25


@pytest.mark.parametrize("texts,expected", [(["haan", "haan", OPEN], "pitch"), (["haan", "haan"], "interest")])
async def test_no_ack_before_the_open_question_the_permission_or_the_close_offer(texts, expected):
    c, rec, lines, r = await at(*texts, ack_rate=1.0)
    assert not any(i.startswith("ack_") for i in raw_ids(r)) and rec.stage == expected and expected in NO_ACK_STAGES


async def test_no_ack_before_the_close_offer_even_at_full_ack_rate():
    c, rec, lines, r = await at(*TO_PERMISSION, "haan", "3000", "haan self", "lanter hai, 400 sqft", "independent house", "411038",
                                ack_rate=1.0)
    assert ids(r) == ["close_offer"]


async def test_an_ack_is_given_between_the_required_items():
    c, rec, lines, r = await at(*TO_PERMISSION, "haan", "3000", ack_rate=1.0)
    assert raw_ids(r)[0].startswith("ack_") and ids(r)[-1] == "ask_meter"
