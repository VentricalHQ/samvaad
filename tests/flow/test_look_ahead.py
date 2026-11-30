"""One reply, several answers: later fields found in the text are captured, so those questions are never asked."""
import pytest

from voice_agent.flow.controller import Controller, Utterance
from voice_agent.flow.record import CallRecord
from voice_agent.nlu.parsers import explicit_meter_owner, explicit_property, explicit_timeline, find_discom
from voice_agent.nlu.types import Intent, Interpretation


class Lines:
    def __init__(self):
        self.values = {}

    def line(self, line_id, mood="normal", **values):
        if line_id in ("ack_bill", "ack_city", "summary_before_slots"):
            raise KeyError(line_id)  # optional naturalness lines: covered by test_naturalness.py
        self.values[line_id] = values
        return Utterance(line_id, line_id, "warm", None)


def make():
    async def interpret(text, record):
        return Interpretation(Intent.OTHER, {}, source="llm")

    rec = CallRecord(call_id="c1", lead_name="Pankaj", started_at=0.0)
    return Controller(rec, Lines(), interpret), rec


def ids(reply):
    return [u.line_id for u in reply.utterances]


async def say(c, *texts):
    r = None
    for t in texts:
        r = await c.on_customer(t)
    return r


# ---------------------------------------------------------------- the explicit-only extractors

@pytest.mark.parametrize("text,name", [
    ("mera BESCOM ka monthly bill 3000 aata hai", "BESCOM"), ("MSEDCL wale hain hum", "MSEDCL"), ("tata power", "Tata Power"),
    ("bill adani ka aata hai", "ADANI"), ("महावितरण का बिल है", "MSEDCL"), ("Torrent Power se hai", "TORRENT"), ("bses", "BSES"),
])
def test_find_discom(text, name):
    assert find_discom(text) == name


@pytest.mark.parametrize("text", ["3000 aata hai", "bijli ka bill", "best offer do", "company ka bill aata hai"])
def test_no_discom_in_an_ordinary_sentence(text):
    assert find_discom(text) is None


@pytest.mark.parametrize("text,kind", [
    ("independent house hai", "independent"), ("hum apartment mein rehte hain", "apartment"), ("flat hai mera", "apartment"),
    ("society mein hai", "society"), ("bungalow hai", "independent"), ("मेरा फ्लैट है", "apartment"), ("सोसाइटी में", "society"),
    ("इंडिपेंडेंट हाउस है", "independent"), ("kothi hai", "independent"),
])
def test_explicit_property(text, kind):
    assert explicit_property(text) == kind


@pytest.mark.parametrize("text", ["ghar hai", "house ka bill 3000", "mera makaan bada hai", "society mein flat hai", "3000 aata hai"])
def test_property_needs_an_explicit_unambiguous_word(text):
    assert explicit_property(text) is None


@pytest.mark.parametrize("text,owner", [("meter mere naam pe hai", "self"), ("mere naam pe meter hai", "self"),
                                        ("meter papa ke naam par hai", "family"), ("मीटर मेरे नाम पर है", "self")])
def test_explicit_meter_owner(text, owner):
    assert explicit_meter_owner(text) == owner


@pytest.mark.parametrize("text", ["mere naam pe hai", "meter laga hai", "mera meter chalu hai", "mere papa ka meter mere naam pe hai",
                                  "meter kiraye par hai"])
def test_the_meter_owner_needs_the_word_meter_and_one_clear_owner(text):
    assert explicit_meter_owner(text) is None


@pytest.mark.parametrize("text", ["is mahine solar lagwana chahte hain", "2 mahine mein install karwana hai", "agle mahine karenge",
                                  "3 mahine mein lagwana chahta hoon", "इस महीने लगवाना चाहते हैं"])
def test_explicit_timeline(text):
    assert explicit_timeline(text)


@pytest.mark.parametrize("text", ["is mahine ka bill 3000 aaya", "is mahine bijli bahut aayi", "mahine mein ek baar bill aata hai",
                                  "3000 aata hai", "kabhi lagwa denge"])
def test_a_timeline_needs_a_time_and_an_intention_and_no_bill_talk(text):
    assert not explicit_timeline(text)


# ---------------------------------------------------------------- the flow

async def at_bill():
    c, rec = make()
    c.start()
    await say(c, "haan", "haan", "haan", "haan")
    return c, rec


async def test_ashwins_sentence_fills_the_bill_and_the_discom_and_the_discom_is_never_asked():
    c, rec = await at_bill()
    r = await c.on_customer("mera BESCOM ka monthly bill 3000 aata hai")
    assert rec.fields["bill_amount"] == 3000 and rec.fields["discom"] == "BESCOM"
    assert ids(r) == ["ask_meter"]
    asked = []
    for text in ("haan hai", "lanter", "400 sqft", "independent house", "411038"):
        r = await c.on_customer(text)
        asked += ids(r)
    assert "ask_discom" not in asked and "ask_discom_city" not in asked
    assert ids(r)[-1] == "close_offer"  # straight from the city to the visit offer


async def test_a_city_in_the_reply_skips_the_location_question():
    c, rec = await at_bill()
    await c.on_customer("Pune mein hum, bill 3000 aata hai")
    assert rec.fields["city"] == "Pune"
    for text in ("haan hai", "lanter", "400 sqft", "independent house"):
        r = await c.on_customer(text)
    assert ids(r)[-1] == "close_offer"  # the location question was skipped: the city was already said


async def test_everything_explicit_in_one_reply_is_captured():
    c, rec = await at_bill()
    r = await c.on_customer("bill 3000 aata hai BESCOM ka, Bangalore mein independent house hai, meter mere naam pe hai")
    assert rec.fields["bill_amount"] == 3000 and rec.fields["discom"] == "BESCOM" and rec.fields["city"] == "Bangalore"
    assert rec.fields["property_type"] == "independent" and rec.fields["meter_status"] == "self"
    assert ids(r) == ["ask_roof_combo"]  # meter and nothing else is left before the roof


async def test_a_value_already_collected_is_never_overwritten():
    c, rec = await at_bill()
    await c.on_customer("BESCOM ka bill 3000 aata hai")
    await say(c, "haan hai", "lanter", "400 sqft", "independent house", "mere naam par", "411038")
    assert rec.fields["discom"] == "BESCOM"
    await c.on_customer("is mahine tak, MSEDCL wale hain")  # at the timeline question: not a correction, not a later stage
    assert rec.fields["discom"] == "BESCOM"


async def test_only_later_stages_are_looked_ahead_to():
    c, rec = await at_bill()
    await say(c, "3000", "haan hai", "lanter", "400 sqft", "independent house")  # now at name_match
    await c.on_customer("papa ke naam pe, flat bhi nahi hai ye")  # "flat": the property stage is already behind us
    assert rec.fields["property_type"] == "independent"


async def test_a_timeline_phrase_with_bill_talk_is_not_a_timeline():
    c, rec = await at_bill()
    await c.on_customer("is mahine ka bill 3000 aaya")
    assert "timeline" not in rec.fields


async def test_a_timeline_with_an_intention_is_captured_and_that_question_skipped():
    c, rec = await at_bill()
    await c.on_customer("bill 3000 aata hai, is mahine solar lagwana chahte hain")
    assert rec.fields["bill_amount"] == 3000 and rec.fields["timeline"] == "is mahine"


async def test_look_ahead_does_not_make_up_fields_from_a_plain_answer():
    c, rec = await at_bill()
    await c.on_customer("3000")
    assert set(rec.fields) == {"identity_ok", "consent", "interested", "permission", "bill_amount"}


async def test_an_apartment_found_ahead_still_goes_through_the_noc_gate():
    c, rec = await at_bill()
    await c.on_customer("bill 3000 aata hai, flat mein rehte hain")
    assert rec.fields["property_type"] == "apartment"
    for text in ("haan hai", "lanter", "400 sqft"):
        r = await c.on_customer(text)
    assert ids(r) == ["ask_noc"]
