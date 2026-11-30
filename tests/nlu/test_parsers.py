import pytest

from voice_agent.nlu.parsers import has_number, normalize, parse_for_stage, parse_global, parse_number
from voice_agent.nlu.types import Intent

STAGES = ["opening", "interest", "pitch", "bill", "meter", "roof_type", "roof_pipe",
          "roof_area", "property", "noc", "name_match", "discom", "location",
          "timeline", "finance", "slot", "close"]


@pytest.mark.parametrize("text,expected", [
    ("teen hazaar", 3000),
    ("तीन हजार", 3000),
    ("साढ़े तीन हजार", 3500),
    ("saadhe teen hazaar", 3500),
    ("डेढ़ हजार", 1500),
    ("dedh hazaar", 1500),
    ("पच्चीस सौ", 2500),
    ("2,500", 2500),
    ("2.5 हजार", 2500),
    ("3000", 3000),
    ("ढाई हजार", 2500),
    ("dhai hazaar", 2500),
    ("do lakh", 200000),
    ("paune do hazaar", 1750),
    ("do teen hazaar", 2000),
    ("teen chaar sau", 300),
    ("bees paanch", 25),
    ("hello", None),
])
def test_parse_number(text, expected):
    assert parse_number(text) == expected


def test_normalize():
    assert normalize("  ज़रूर,  Haan!! ") == "जरूर haan"


def test_bill_ignores_small_bare_numbers():
    assert parse_for_stage("bill", "do") is None
    assert parse_for_stage("bill", "50") is None


def test_bill_amount():
    r = parse_for_stage("bill", "teen hazaar")
    assert r.fields == {"bill_amount": 3000} and r.source == "parser"
    assert parse_for_stage("bill", "bill 2500 aata hai").fields == {"bill_amount": 2500}


@pytest.mark.parametrize("text,expected", [
    ("lanter wali chhat", "rcc"),
    ("RCC hai", "rcc"),
    ("लेंटर", "rcc"),
    ("पक्की छत है", "pakki"),
    ("टीन शेड गोल पाइप", "tin_round"),
    ("tin shed round pipe", "tin_round"),
    ("tin shed square pipe", "tin_square"),
    ("टीन चौकोर", "tin_square"),
    ("tin shed", "tin_unknown"),
    ("गट्टरपट्टी", "gattarpatti"),
    ("गार्डर पट्टी वाली छत है", "gattarpatti"),
    ("गट्टर पट्टी", "gattarpatti"),
    ("garder patti hai", "gattarpatti"),
    ("पट्टी वाली छत", "gattarpatti"),
    ("लेंटी वाली छत है", "rcc"),
    ("लिंटर है", "rcc"),
    ("linter wali chhat", "rcc"),
    ("lenter", "rcc"),
    ("gattarpatti hai", "gattarpatti"),
    ("eit ki chhat", "rbc"),
    ("brick slab", "rbc"),
])
def test_roof_types(text, expected):
    assert parse_for_stage("roof_type", text).fields == {"roof_type": expected}


def test_roof_type_unrecognised():
    assert parse_for_stage("roof_type", "pata nahi").intent == Intent.DONT_KNOW  # an answer, see test_dont_know


def test_roof_pipe_stage():
    assert parse_for_stage("roof_pipe", "round").fields == {"roof_type": "tin_round"}
    assert parse_for_stage("roof_pipe", "चौकोर").fields == {"roof_type": "tin_square"}


@pytest.mark.parametrize("text,expected", [
    ("30 गज", 270),
    ("28 gaj", 252),
    ("20 by 15", 300),
    ("20 बाय 15", 300),
    ("20 x 15", 300),
    ("500 sqft", 500),
    ("500 square feet", 500),
    ("500 स्क्वायर फीट", 500),
])
def test_roof_area(text, expected):
    assert parse_for_stage("roof_area", text).fields == {"roof_area_sqft": expected}


@pytest.mark.parametrize("text,expected", [
    ("दोपहर वाला", 2),
    ("pehla", 1),
    ("पहला wala", 1),
    ("subah", 1),
    ("doosra", 2),
    ("teesra", 3),
    ("shaam", 3),
    ("3", 3),
    ("second", 2),
])
def test_slot_words(text, expected):
    assert parse_for_stage("slot", text).fields == {"slot": expected}


def test_pincode():
    assert parse_for_stage("location", "411 038").fields == {"pincode": "411038"}
    assert parse_for_stage("location", "pincode 411038 hai").fields == {"pincode": "411038"}
    assert parse_for_stage("location", "Pune") is None


@pytest.mark.parametrize("stage,text,key,val", [
    ("consent", "haan ji", "consent", True),
    ("consent", "नहीं अभी नहीं", "consent", False),
    ("interest", "हाँ", "interested", True),
    ("interest", "nahi", "interested", False),
    ("permission", "bilkul", "permission", True),
    ("noc", "ok theek hai", "noc_ok", True),
    ("noc", "nahi hai", "noc_ok", False),
    ("loan", "ji", "loan_interest", True),
])
def test_yes_no_stages(stage, text, key, val):
    assert parse_for_stage(stage, text).fields == {key: val}


def test_yes_no_mixed_returns_none():
    assert parse_for_stage("consent", "haan nahi pata").intent != Intent.ANSWER


@pytest.mark.parametrize("stage", STAGES)
@pytest.mark.parametrize("text", ["please call mat karo", "कॉल मत करो", "don't call me", "dobara call mat karna"])
def test_dnc_phrases(stage, text):
    assert parse_global(text) == Intent.DNC
    r = parse_for_stage(stage, text)
    assert r is not None and r.intent == Intent.DNC


@pytest.mark.parametrize("text,expected", [
    ("wrong number hai", Intent.WRONG_NUMBER),
    ("गलत नंबर", Intent.WRONG_NUMBER),
    ("maine enquiry nahi ki", Intent.WRONG_NUMBER),
    ("abhi busy hoon", Intent.BUSY),
    ("baad mein baat karte hain", Intent.BUSY),
    ("बाद में कॉल करना", Intent.BUSY),
    ("beta se puchna padega", Intent.ASK_FAMILY),
    ("पापा से पूछना पड़ेगा", Intent.ASK_FAMILY),
    ("already laga hua hai", Intent.ALREADY_INSTALLED),
    ("पहले से लगा है", Intent.ALREADY_INSTALLED),
    ("tata power se baat ho gayi", Intent.COMPETITOR),
    ("interested nahi hoon", Intent.NOT_INTERESTED),
    ("nahi chahiye", Intent.NOT_INTERESTED),
])
def test_global_intents(text, expected):
    assert parse_global(text) == expected


def test_global_none_for_plain_answer():
    assert parse_global("teen hazaar") is None
    assert parse_global("haan") is None


@pytest.mark.parametrize("text,expected", [
    ("haan hai", "self"),
    ("nahi hai", "none"),
    ("papa ke naam par hai", "family"),
    ("kiraye ka hai, owner ke naam", "other_name"),
    ("pata nahi", "not_sure"),
    ("temporary meter hai", "temporary"),
    ("apply kiya hai", "applied"),
    ("apply karunga", "will_apply"),
])
def test_meter_stage(text, expected):
    assert parse_for_stage("meter", text).fields == {"meter_status": expected}


@pytest.mark.parametrize("text,expected", [
    ("independent house hai", "independent"),
    ("apartment mein flat hai", "apartment"),
    ("society hai", "society"),
    ("दुकान है", "commercial"),
    ("society mein flat", "society"),
])
def test_property_stage(text, expected):
    r = parse_for_stage("property", text)
    assert (r.fields["property_type"] if r else None) == expected


@pytest.mark.parametrize("text,expected", [
    ("mere naam par hai", "self"), ("papa ke naam", "family"), ("kiraye par hai", "other"),
    ("haan", "self"), ("nahi", "other"),
])
def test_name_match_stage(text, expected):
    assert parse_for_stage("name_match", text).fields == {"name_match": expected}


def test_discom_and_timeline_parsers():
    assert parse_for_stage("discom", "MSEDCL hai").fields == {"discom": "MSEDCL"}
    assert parse_for_stage("discom", "Adani Electricity").intent == Intent.ANSWER  # not "competitor" here
    assert parse_for_stage("discom", "pata nahi").intent == Intent.DONT_KNOW
    assert parse_for_stage("timeline", "is mahine karna hai").fields == {"timeline": "is mahine karna hai"}


@pytest.mark.parametrize("text", [
    "teeno mein se koi time nahi chalega, shaam ko office hota hoon",
    "subah nahi dopahar",
    "pehla nahi chalega",
])
def test_slot_with_negation_is_left_to_the_llm(text):
    assert parse_for_stage("slot", text) is None


def test_slot_without_negation_still_parsed():
    assert parse_for_stage("slot", "shaam wala theek rahega").fields == {"slot": 3}


@pytest.mark.parametrize("text", [
    "mujhe is mein interest nahi hai",
    "interest nhi hai mera",
    "इंटरेस्ट नहीं है",
    "इंटरेस्टेड नहीं हूँ",
    "mujhe dilchaspi nahi hai",
    "दिलचस्पी नहीं है",
])
def test_not_interested_spelling_variants(text):
    assert parse_global(text) == Intent.NOT_INTERESTED


@pytest.mark.parametrize("stage", ["meter", "roof_type", "bill", "property", "slot"])
def test_not_interested_beats_the_stage_yes_no(stage):
    # a bare "nahi" at the meter stage means "no meter", but this sentence is a refusal
    r = parse_for_stage(stage, "nahi nahi, mujhe is mein interest nahi hai")
    assert r is not None and r.intent == Intent.NOT_INTERESTED


@pytest.mark.parametrize("text,expected", [
    ("3000", True), ("teen hazaar", True), ("साढ़े तीन हजार", True), ("do sau gaj", True),
    ("three thousand rupees", True), ("About fifteen hundred square feet", True), ("a couple of lakh", True),
    ("३०००", True),
    ("last bill toh yaad nahi, har mahine alag aata hai, garmi mein AC chalta hai toh kaafi badh jata hai", False),
    ("kaafi zyada aata hai", False), ("", False),
])
def test_has_number(text, expected):
    assert has_number(text) is expected


@pytest.mark.parametrize("text", ["नमस्ते", "namaste", "hello", "हेलो", "boliye", "haan ji boliye", "हेलो हेलो बोलिए"])
def test_pickup_words_at_the_opening_are_consent(text):
    assert parse_for_stage("opening", text).fields == {"consent": True}


@pytest.mark.parametrize("stage", ["interest", "bill", "meter", "slot"])
def test_pickup_words_mean_nothing_at_other_stages(stage):
    assert parse_for_stage(stage, "नमस्ते") is None


@pytest.mark.parametrize("text", [
    "bola na mujhe baar baar phone mat karna",
    "mujhe phone na karo",
    "फोन मत करो",
    "कॉल नहीं करना",
    "number hata do apna list se",
    "mera number list se nikal do",
    "नंबर हटा दो",
])
def test_more_stop_requests(text):
    assert parse_global(text) == Intent.DNC


@pytest.mark.parametrize("text", ["phone number 9876543210 hai", "list mein naam hai mera", "call kar sakte ho kal"])
def test_those_words_alone_are_not_a_stop_request(text):
    assert parse_global(text) != Intent.DNC


@pytest.mark.parametrize("text", [
    "ghar banwaya tha tab chhat dhalwayi thi, ab tak koi problem nahi",
    "chhat ki dhalai hui hai", "dhalwai ho chuki hai", "छत की ढलाई हुई है", "ढलवाई करवाई थी",
    "chhat dhala hua hai", "chhat dhali hui hai", "छत ढला हुआ है", "casting ki hui hai", "pakka lenter hai", "slab daali hui hai",
])
def test_cast_roof_wording_is_rcc(text):
    assert parse_for_stage("roof_type", text).fields == {"roof_type": "rcc"}


def test_brick_still_wins_over_slab_wording():
    assert parse_for_stage("roof_type", "eit ki chhat, slab daali hui").fields == {"roof_type": "rbc"}


@pytest.mark.parametrize("text,expected", [("haan sahi hai", True), ("ji bilkul", True), ("हाँ", True),
                                           ("nahi, aisa nahi hai", False), ("नहीं", False)])
def test_confirm_stage_is_a_yes_no(text, expected):
    assert parse_for_stage("confirm", text).fields == {"confirm": expected}


def test_confirm_stage_ignores_unclear_replies():
    assert parse_for_stage("confirm", "dekhte hain aage kya hota hai") is None


@pytest.mark.parametrize("text", [
    "meter chalu hai", "mera meter chal raha hai", "meter laga hua hai", "meter laga hai", "working hai", "meter hai",
    "bijli ka connection toh hai par abhi naya laga hai", "मीटर चालू है", "मीटर लगा हुआ है", "मीटर चल रहा है", "मीटर है",
])
def test_meter_present_wording_means_self(text):
    assert parse_for_stage("meter", text).fields == {"meter_status": "self"}


@pytest.mark.parametrize("text,status", [
    ("papa ke naam pe chalu hai", "family"), ("meter laga hua hai, kiraye par hai", "other_name"),
    ("mere naam par chal raha hai", "self"), ("पापा के नाम पर चालू है", "family"),
])
def test_a_name_with_the_present_wording_still_picks_the_owner(text, status):
    assert parse_for_stage("meter", text).fields == {"meter_status": status}


@pytest.mark.parametrize("text", ["nahi laga", "laga nahi hai", "meter nahi laga hua hai", "chalu nahi hai", "meter nahi hai",
                                  "नहीं लगा", "मीटर नहीं लगा हुआ है"])
def test_negated_wording_is_not_a_present_meter(text):
    assert parse_for_stage("meter", text).fields == {"meter_status": "none"}


@pytest.mark.parametrize("text,status", [("temporary meter laga hai", "temporary"), ("apply kiya hai, laga nahi hai", "applied"),
                                         ("pata nahi, laga hai ya nahi", "not_sure")])
def test_pending_and_unsure_wording_still_wins_over_present(text, status):
    assert parse_for_stage("meter", text).fields == {"meter_status": status}


@pytest.mark.parametrize("text", ["जी।", "हाँ।", "हम्म...", "ok.", "जी॥", "हाँ जी!", "kya?", "ji,", "हम्म, ठीक।"])
def test_punctuation_never_hides_a_filler(text):
    from voice_agent.nlu.parsers import substantive_words

    assert substantive_words(text) == []


@pytest.mark.parametrize("text", [
    "क्या बोला आपने?", "kya bola", "kya kaha aapne", "phir se boliye", "dobara boliye", "फिर से बोलिए", "ek baar phir se boliye",
    "samjha nahi", "samajh nahi aaya", "समझ नहीं आया", "suna nahi", "सुनाई नहीं दिया", "sorry?", "pardon", "क्या?", "kya?",
    "awaaz nahi aayi", "आवाज नहीं आ रही", "can you repeat that", "come again",
])
def test_repeat_requests_are_a_global_intent(text):
    assert parse_global(text) == Intent.REPEAT
    for stage in ("opening", "discom", "bill", "slot", "close", "confirm"):
        r = parse_for_stage(stage, text)
        assert r.intent == Intent.REPEAT and r.fields == {}, (stage, text)


@pytest.mark.parametrize("text", [
    "kya subsidy milegi", "kya loan milta hai", "samajh gaya", "mujhe sunai deta hai theek se", "dobara call mat karo",
    "bill kya hota hai teen hazaar", "sorry main busy hoon", "3000", "haan",
])
def test_ordinary_sentences_are_not_repeat_requests(text):
    assert parse_global(text) != Intent.REPEAT


@pytest.mark.parametrize("text,owner", [
    ("ghar aur meter dono mere naam par hai", "self"), ("meter aur ghar dono papa ke naam pe hain", "family"),
    ("घर और मीटर दोनों मेरे नाम पर हैं", "self"), ("makaan bhi mere naam pe hai", "self"), ("dono papa ke naam pe hain", "family"),
])
def test_house_and_meter_owner(text, owner):
    from voice_agent.nlu.parsers import house_and_meter_owner

    assert house_and_meter_owner(text) == owner


@pytest.mark.parametrize("text", ["mere hi naam pe hai", "papa ke naam pe hai", "meter chalu hai", "ghar kiraye ka hai, kiraye par hai",
                                  "ghar aur meter dono kiraye par hain", "ghar bada hai"])
def test_house_and_meter_owner_needs_both_a_house_and_a_self_or_family_owner(text):
    from voice_agent.nlu.parsers import house_and_meter_owner

    assert house_and_meter_owner(text) is None


@pytest.mark.parametrize("text", ["nahi", "nahi bas", "bas", "that's all", "no thanks", "कोई सवाल नहीं", "koi sawal nahi hai",
                                  "nothing more", "thik hai bas", "बस"])
def test_no_more_questions_at_the_close(text):
    r = parse_for_stage("close", text)
    assert r.intent == Intent.ANSWER and r.fields == {}


@pytest.mark.parametrize("text", ["nahi, ek sawal hai", "ek question tha", "haan ek sawal puchna tha", "subsidy kitni milegi"])
def test_a_question_at_the_close_is_left_to_the_llm(text):
    assert parse_for_stage("close", text) is None


@pytest.mark.parametrize("text,status", [
    ("mere hi naam pe hai", "self"), ("मेरे ही नाम पे है", "self"), ("mere bhi naam par hai", "self"), ("मेरे भी नाम पर है", "self"),
    ("apne hi naam par hai", "self"), ("अपने ही नाम पर है", "self"), ("papa ke hi naam pe hai", "family"),
])
def test_an_emphatic_my_own_name_is_still_self(text, status):
    assert parse_for_stage("meter", text).fields == {"meter_status": status}
    assert parse_for_stage("name_match", text).fields == {"name_match": status}


@pytest.mark.parametrize("text", ["cement ki", "सीमेंट की है", "सीमेंट सरिया की ढलाई है", "sariya cement hai", "लेंटर वाली पक्की है"])
def test_cement_and_lenter_mean_a_cast_roof(text):
    assert parse_for_stage("roof_type", text).fields == {"roof_type": "rcc"}


@pytest.mark.parametrize("text", ["पक्की है", "pakki hai", "pakka", "haan pakki", "पक्का है", "pakki chhat hai", "pucca hai", "haan pakka hai", "pakki hai bilkul", "पक्की"])
def test_a_bare_pakki_is_not_taken_as_a_cast_roof(text):
    assert parse_for_stage("roof_type", text).fields == {"roof_type": "pakki"}


@pytest.mark.parametrize("text", ["ईंट गाटर की है", "गाटर पट्टी", "पट्टी वाली", "RBC hai", "eent ki chhat"])
def test_brick_and_girder_words_are_the_unsuitable_roof(text):
    assert parse_for_stage("roof_type", text).fields["roof_type"] in ("rbc", "gattarpatti")


@pytest.mark.parametrize("text,expected", [("हाँ लगा है", {"meter_present": True}), ("नहीं है", {"meter_status": "none"}), ("temporary लगा है", {"meter_status": "temporary"}),
                                           ("application kiya hai", {"meter_status": "applied"}), ("मेरे नाम पे है", {"meter_status": "self"})])
def test_the_govt_meter_question(text, expected):
    assert parse_for_stage("meter_present", text).fields == expected


@pytest.mark.parametrize("text,slot", [("साढ़े नौ", 1), ("साढ़े बारह वाला", 2), ("चार बजे", 3), ("शाम चार", 3)])
def test_the_slot_times_the_offer_names(text, slot):
    assert parse_for_stage("slot", text).fields == {"slot": slot}


def test_the_simpler_roof_size_question_takes_a_yes_or_a_no():
    assert parse_for_stage("roof_area_help", "हाँ").fields == {"roof_area_sqft": 250}
    assert parse_for_stage("roof_area_help", "नहीं").fields == {"roof_area_sqft": 100}


@pytest.mark.parametrize("text", ["ईंट की पक्की छत है", "eit ki pakki chhat", "pakki brick wali", "pakki hai par eit ki"])
def test_pakki_with_brick_is_not_rcc(text):
    assert parse_for_stage("roof_type", text).fields == {"roof_type": "rbc"}


@pytest.mark.parametrize("text,expected", [("टीन की है", "tin_unknown"), ("tin ki hai", "tin_unknown"), ("patra hai", "tin_unknown"),
                                           ("टीन", "tin_unknown"), ("tin shed", "tin_unknown")])
def test_tin_still_leads_to_the_pipe_question(text, expected):
    assert parse_for_stage("roof_type", text).fields == {"roof_type": expected}


@pytest.mark.parametrize("text", ["pakki hai ya tin ki, pata nahi", "पक्की और टीन दोनों"])
def test_pakki_and_tin_together_is_left_to_the_llm(text):
    assert parse_for_stage("roof_type", text) is None


@pytest.mark.parametrize("text,expected", [
    ("चौकोर वाले", "tin_square"), ("चौकोर वाला है", "tin_square"), ("chaukor wale", "tin_square"), ("square wale", "tin_square"),
    ("square", "tin_square"), ("squre pipe", "tin_square"), ("चौकोन वाले", "tin_square"), ("chaukon wale hain", "tin_square"),
    ("गोल वाले", "tin_round"), ("gol wale", "tin_round"), ("round", "tin_round"), ("round wale pipe", "tin_round"),
    ("गोल पाइप", "tin_round"), ("gol hain", "tin_round"), ("गोलाकार", "tin_round"), ("golakar wale", "tin_round"),
])
def test_pipe_shape_variants_at_the_pipe_question(text, expected):
    assert parse_for_stage("roof_pipe", text).fields == {"roof_type": expected}


@pytest.mark.parametrize("text", ["callback नहीं चाहिए", "call back नहीं चाहिए", "नहीं, callback नहीं चाहिए, visit रख दीजिए", "callback nahi chahiye", "no callback"])
def test_a_no_to_a_callback_is_not_a_callback_request(text):
    from voice_agent.nlu.parsers import parse_global

    assert parse_global(text) != Intent.BUSY


@pytest.mark.parametrize("text", ["मुझे callback चाहिए", "please callback", "callback कर दीजिए"])
def test_asking_for_a_callback_still_is_one(text):
    from voice_agent.nlu.parsers import parse_global

    assert parse_global(text) == Intent.BUSY
