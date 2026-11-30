import json
import time
from types import SimpleNamespace

import pytest

from voice_agent.nlu.responder import Responder, guardrail, has_roman_hindi, load_fact_sheet, load_persona

FACTS = load_fact_sheet()
PERSONA = load_persona()


def turn(speaker, text):
    return SimpleNamespace(speaker=speaker, text=text)


def move(line_id, text):
    return SimpleNamespace(line_id=line_id, text=text)


def record(fields=None, customer_said=("bill teen hazaar aata hai",)):
    turns = [turn("bot", "आपका bill कितना आता है?")] + [turn("customer", t) for t in customer_said]
    return SimpleNamespace(turns=turns, fields=fields or {})


ASK_METER = move("ask_meter", "और आपके घर में सरकारी बिजली का meter लगा हुआ है, जो किसके नाम पर है?")
ACK = move("ack_1", "अच्छा")
STATEMENT = move("question_noted", "अच्छा सवाल है, मैंने note कर लिया है.")
GOOD = "अच्छा जी, तो bill तीन हज़ार के आस-पास है. और घर का सरकारी meter किसके नाम पर है?"


def ok(text, moves=(ASK_METER,), rec=None):
    return guardrail(text, rec or record(), list(moves), FACTS)


def test_a_good_reply_passes():
    assert ok(GOOD) == (True, "")


@pytest.mark.parametrize("text,fragment", [
    ("अच्छा, bill ₹3000 का है. meter किसके नाम पर है?", "banned"),
    ("अच्छा, 50% तक बचत होगी. meter किसके नाम पर है?", "banned"),
    ("जी, हम guarantee देते हैं. meter किसके नाम पर है?", "banned"),
    ("जी, installation बिल्कुल free installation है. meter किसके नाम पर है?", "banned"),
    ("जी, discount भी मिलेगा. meter किसके नाम पर है?", "banned"),
    ("जी, insurance भी है. meter किसके नाम पर है?", "banned"),
    ("आपका slot confirmed है. meter किसके नाम पर है?", "banned"),
    ("आपका slot confirm हो गया है. meter किसके नाम पर है?", "banned"),
    ("आपका bill कम हो जाएगा. meter किसके नाम पर है?", "banned"),
    ("बस limited slots बचे हैं. meter किसके नाम पर है?", "banned"),
    ("पाँच हज़ार रुपये बचेंगे. meter किसके नाम पर है?", "banned"),
])
def test_banned_words_fail(text, fragment):
    good, reason = ok(text)
    assert not good and reason.startswith(fragment), reason


def test_confirm_in_the_future_tense_is_allowed():
    assert ok("ठीक है, हमारी team WhatsApp पर confirm करेगी. meter किसके नाम पर है?")[0]


def test_invented_numbers_fail_but_numbers_the_customer_said_or_the_slots_pass():
    good, reason = ok("अच्छा, 5000 का bill है. meter किसके नाम पर है?")
    assert not good and reason == "invented_number:5000"
    assert ok("अच्छा, 3000 का bill है. meter किसके नाम पर है?", rec=record(customer_said=("bill 3,000 hai",)))[0]
    assert ok("अच्छा, 3000 का bill है. meter किसके नाम पर है?", rec=record({"bill_amount": 3000}, ("bill hai",)))[0]
    assert ok("कल सुबह 9:30 से 11:30 तक या शाम 4 से 6 तक, कौन सा ठीक रहेगा?", moves=[move("offer_slots", "कल सुबह?")])[0]
    assert not ok("कल 10:30 बजे, कौन सा ठीक रहेगा?", moves=[move("offer_slots", "कल?")])[0]
    assert not ok("अच्छा, ३५०० का bill है. meter किसके नाम पर है?")[0]  # Devanagari digits count too


def test_romanised_hindi_fails_and_english_words_pass():
    good, reason = ok("Aapka meter kiske naam par hai? Bahut achha, aap bataiye?")
    assert not good and reason == "romanised_hindi"
    assert not ok("अच्छा जी, aapka meter किसके नाम पर hai?")[0]
    assert ok("बढ़िया, solar के लिए roof और meter दोनों ज़रूरी हैं. meter किसके नाम पर है?")[0]
    assert ok("ठीक है, to the point पर आते हैं. meter किसके नाम पर है?")[0]  # "to"/"the" are English
    assert has_roman_hindi("kya aap") and not has_roman_hindi("बढ़िया design और installation")


def test_missing_question_fails_when_a_move_asks_one():
    good, reason = ok("अच्छा जी, तो bill तीन हज़ार के आस-पास है.")
    assert not good and reason == "missing_question"
    good, reason = ok("meter किसके नाम पर है, यह बता दीजिए. अच्छा जी.")  # the question is not last
    assert not good and reason == "missing_question"
    assert ok("ठीक है जी, मैंने note कर लिया है.", moves=[STATEMENT])[0]  # no question needed for a statement


def test_human_claims_and_unasked_ai_mentions_fail():
    for text in ["जी, मैं एक इंसान हूँ. meter किसके नाम पर है?", "मेरे घर में भी solar है. meter किसके नाम पर है?",
                 "I am a human. meter किसके नाम पर है?", "main insaan hoon. meter किसके नाम पर है?"]:
        assert not ok(text)[0], text
    good, reason = ok("जी, मैं AI assistant हूँ. meter किसके नाम पर है?")
    assert not good and reason == "mentions_ai"
    # allowed when the move is the answer to "are you AI"
    assert ok("जी, मैं SolarSquare की AI assistant हूँ.", moves=[move("faq_are_you_ai", "जी, मैं AI हूँ.")])[0]


def test_too_long_replies_fail():
    long_words = "अच्छा जी " + "बहुत " * 40 + "ठीक. meter किसके नाम पर है?"
    assert ok(long_words)[1] == "too_long_words"
    four = "अच्छा. ठीक है. समझ गई. बढ़िया. meter किसके नाम पर है?"
    assert ok(four)[1] == "too_long_sentences"


def test_empty_markup_and_placeholders_fail():
    assert ok("")[1] == "empty" and ok("   ")[1] == "empty"
    assert ok("अच्छा {name} जी. meter किसके नाम पर है?")[1] == "markup"
    assert ok("```json\nअच्छा```")[1] == "markup"


# ---- Responder.write: every failure falls back (returns None) ---------------------------------------

def chat_returning(raw):
    def chat(messages):
        chat.messages = messages
        return raw
    return chat


async def write(raw, moves=(ASK_METER,), rec=None, timeout_s=2.5):
    chat = raw if callable(raw) else chat_returning(raw)
    r = Responder(chat, PERSONA, FACTS, timeout_s=timeout_s)
    return r, await r.write(list(moves), rec or record())


async def test_good_reply_is_returned_and_counted():
    r, text = await write(json.dumps({"reply": GOOD}))
    assert text == GOOD and r.stats["generated"] == 1 and r.last_failure is None


@pytest.mark.parametrize("raw,reason", [
    (json.dumps({"reply": "अच्छा, 50% बचत. meter किसके नाम पर है?"}), "banned:%"),
    (json.dumps({"reply": "अच्छा, 5000 का bill. meter किसके नाम पर है?"}), "invented_number:5000"),
    (json.dumps({"reply": "Aap ka meter kiske naam par hai?"}), "romanised_hindi"),
    (json.dumps({"reply": "अच्छा जी, तो bill तीन हज़ार है."}), "missing_question"),
    (json.dumps({"reply": "जी, मैं इंसान हूँ. meter किसके नाम पर है?"}), "human_claim"),
    (json.dumps({"reply": "बहुत " * 50 + "meter किसके नाम पर है?"}), "too_long_words"),
    ("sorry, I cannot do that", "invalid_json"),
    (json.dumps({"text": "no reply key"}), "invalid_json"),
    (json.dumps({"reply": ["a", "list"]}), "invalid_json"),
    ('{"reply": "अच्छा जी, तो bill', "invalid_json"),  # cut off
    ("[1, 2]", "invalid_json"),
])
async def test_every_failure_falls_back_with_a_reason(raw, reason):
    r, text = await write(raw)
    assert text is None
    assert r.last_failure is not None and r.last_failure.startswith(reason.split(":")[0])
    assert r.stats[f"fallback:{r.last_failure}"] == 1 and r.stats["generated"] == 0


async def test_exceptions_timeouts_and_cut_off_replies_fall_back():
    def boom(messages):
        raise RuntimeError("api down")

    r, text = await write(boom)
    assert text is None and r.last_failure == "error:RuntimeError"

    def slow(messages):
        time.sleep(0.4)
        return json.dumps({"reply": GOOD})

    r, text = await write(slow, timeout_s=0.05)
    assert text is None and r.last_failure == "timeout"

    def cut(messages):
        return json.dumps({"reply": GOOD})

    cut.last_meta = {"finish_reason": "length"}
    r, text = await write(cut)
    assert text is None and r.last_failure == "cut_off"


async def test_the_prompt_has_persona_facts_moves_known_fields_and_the_last_eight_turns():
    rec = record({"bill_amount": 3000, "city": "Pune"}, ("bill teen hazaar aata hai",))
    rec.turns = [turn("customer" if i % 2 else "bot", f"line{i}") for i in range(12)] + rec.turns
    chat = chat_returning(json.dumps({"reply": GOOD}))
    r = Responder(chat, PERSONA, FACTS)
    await r.write([ACK, ASK_METER], rec)
    system, user = chat.messages[0]["content"], chat.messages[1]["content"]
    assert "You are Pari" in system and "ONE or TWO short sentences" in system
    assert "IIT Bombay" in system and "grid backup" in system and "साढ़े बारह से साढ़े दो" in system  # facts and slots
    assert "Never say:" in system and "Good replies:" in system and "Bad replies:" in system
    assert 'OUTPUT FORMAT: return ONLY a JSON object with exactly one key, {"reply"' in system
    assert "never any customer details (names, phone numbers, addresses, fields)" in system
    assert "END your reply with that question" in system
    assert "- monthly electricity bill: 3000" in user and "- city: Pune" in user
    assert "[ack_1] अच्छा" in user and "[ask_meter] और आपके घर में सरकारी" in user  # the moves, with their scripted text
    assert "line5" not in user and "line6" in user  # 14 turns in all, so only the last 8 (line6 onwards)
    assert user.index("[ack_1]") < user.index("[ask_meter]")  # order of the moves is kept


def test_known_facts_are_plain_lines_never_a_dump_the_model_could_echo():
    from voice_agent.nlu.responder import known_facts

    text = known_facts({"bill_amount": 3000, "city": "Pune", "noc_ok": True, "loan_interest": False,
                        "questions": ["x"], "callback_at": "2026-11-27T17:00", "slot": 2, "pincode": ""})
    assert text == "- monthly electricity bill: 3000\n- can get NOC: yes\n- city: Pune\n- interested in a loan: no"
    assert known_facts({}) == "- nothing yet"
    assert "{" not in text and "[" not in text and '"' not in text


async def test_the_user_message_has_no_json_or_dict_dump():
    rec = record({"bill_amount": 3000, "city": "Pune", "questions": ["kya sab free hai?"], "callback_at": "x"})
    chat = chat_returning(json.dumps({"reply": GOOD}))
    await Responder(chat, PERSONA, FACTS).write([ASK_METER], rec)
    user = chat.messages[1]["content"]
    assert "{" not in user and "}" not in user and "kya sab free" not in user and "callback_at" not in user


async def test_one_retry_when_the_reply_is_another_schema_then_success():
    replies = iter(['{"customer_name": "Customer", "phone_number": "9999912345", "address": "Pune"}',
                    json.dumps({"reply": GOOD})])
    seen = []

    def chat(messages):
        seen.append(messages)
        return next(replies)

    r = Responder(chat, PERSONA, FACTS, timeout_s=2.0)
    text = await r.write([ASK_METER], record())
    assert text == GOOD and r.stats["retry"] == 1 and r.stats["generated"] == 1
    assert "Reminder: answer with ONLY" in seen[1][-1]["content"] and "Reminder" not in seen[0][-1]["content"]


async def test_two_hijacked_replies_fall_back_and_no_retry_when_time_is_short_or_on_other_failures():
    bad = '{"fields": {"city": "Pune"}}'
    r = Responder(lambda m: bad, PERSONA, FACTS, timeout_s=2.0)
    assert await r.write([ASK_METER], record()) is None and r.last_failure == "invalid_json" and r.stats["retry"] == 1

    calls = []

    def slow_bad(messages):
        calls.append(1)
        time.sleep(0.25)
        return bad

    r = Responder(slow_bad, PERSONA, FACTS, timeout_s=0.5)  # less than 0.4 s left after the first attempt
    assert await r.write([ASK_METER], record()) is None and len(calls) == 1 and r.stats["retry"] == 0

    calls.clear()

    def banned(messages):
        calls.append(1)
        return json.dumps({"reply": "50% बचत. meter किसके नाम पर है?"})

    r = Responder(banned, PERSONA, FACTS)
    assert await r.write([ASK_METER], record()) is None and len(calls) == 1  # a guardrail failure is not retried


def test_verbosity_rules_and_the_word_cap():
    style = " ".join(PERSONA["style"])
    assert "Reflect AT MOST ONE key detail" in style and "2 to 4 words" in style
    assert "about 18 words and never go over 30" in style
    words31 = "बहुत " * 28 + "ठीक है. meter किसके नाम पर है?"
    assert len(words31.split()) > 30 and guardrail(words31, record(), [ASK_METER], FACTS)[1] == "too_long_words"
    for ex in PERSONA["good_examples"]:
        assert len(ex["reply"].split()) <= 24, ex["reply"]  # the examples model the target, not the cap


def test_build_session_gives_the_responder_a_low_temperature(monkeypatch, tmp_path):
    from voice_agent.config import Settings
    from voice_agent.events import EventBus
    from voice_agent.session import build_session

    temps = []

    def fake_sarvam_chat(settings, *, temperature=0.2):
        temps.append(temperature)
        return lambda messages: "{}"

    monkeypatch.setattr("voice_agent.nlu.interpreter.sarvam_chat", fake_sarvam_chat)
    store = SimpleNamespace(recording_path=lambda i: tmp_path / i, save=lambda r: None)
    settings = Settings(sarvam_api_key="x")
    s = build_session(settings, EventBus(), store, "Pankaj", mic_factory=lambda: None, player=SimpleNamespace(),
                      mode="natural")
    assert temps == [0.2, 0.45] and s.responder is not None and s.responder.timeout_s == 1.7
    temps.clear()
    s = build_session(settings, EventBus(), store, "Pankaj", mic_factory=lambda: None, player=SimpleNamespace(),
                      mode="script")
    assert temps == [0.2] and s.responder is None


async def test_topic_lets_the_reply_open_with_a_short_response_but_never_adds_questions():
    chat = chat_returning(json.dumps({"reply": GOOD}))
    r = Responder(chat, PERSONA, FACTS)
    await r.write([ASK_METER], record(), topic="bill बहुत आता है")
    user = chat.messages[1]["content"]
    assert "The customer's last remark was about: bill बहुत आता है." in user
    assert "open by responding to it in about 6 to 10 words" in user
    assert "ask ONLY the question in the moves. Do not add any other question." in user

    chat = chat_returning(json.dumps({"reply": GOOD}))
    await Responder(chat, PERSONA, FACTS).write([ASK_METER], record())  # no topic: no such paragraph
    assert "last remark was about" not in chat.messages[1]["content"]
