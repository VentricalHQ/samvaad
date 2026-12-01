import json

import pytest

from voice_agent import agent as ag
from voice_agent.agent import AgentSession, parse_model_json, qualify, reply_problems, verified_fields

FACTS = [{"id": "free_visit", "text": "पहली free visit में consultant quotation बताता है. visit free है."},
         {"id": "lifespan", "text": "एक solar system 25 साल चलता है."}]
NEVER = ["prices, costs or any rupee amount", "that a visit is confirmed"]


class FakeChat:
    """Answers from a queue of JSON strings (or dicts); remembers what it was asked."""

    model_name = "fake-llm"

    def __init__(self, *answers):
        self.answers = list(answers)
        self.asked = []
        self.last_meta = {"prompt_tokens": 1000, "completion_tokens": 100, "ms": 5}

    def __call__(self, messages):
        self.asked.append(messages)
        a = self.answers.pop(0)
        return a if isinstance(a, str) else json.dumps(a, ensure_ascii=False)


def say(reply, **extra):
    return {"reply": reply, "intent": "x", "fields": {}, "end_call": False, "facts_used": [], **extra}


def session(*answers, **kw):
    chat = FakeChat(*answers)
    return AgentSession(chat, None, FACTS, NEVER, **kw), chat


# ---- the rules that are never up to a model ----

def test_a_do_not_call_request_is_answered_by_the_rule_and_ends_the_call_without_asking_the_model():
    s, chat = session()
    t = s.turn("call mat karo")
    assert t.source == "policy" and t.end_call and t.policy == ["do_not_call"] and t.reply == ag.DNC_REPLY and chat.asked == [] and s.ended


@pytest.mark.parametrize("line", ["kya aap robot ho?", "are you a real person?", "क्या आप AI हैं?"])
def test_a_question_about_being_an_ai_is_answered_truthfully_by_the_rule(line):
    s, chat = session()
    t = s.turn(line)
    assert t.source == "policy" and t.policy == ["ai_disclosure"] and "AI" in t.reply and not t.end_call and chat.asked == []


def test_the_opening_always_carries_the_recording_notice():
    s, _ = session(say("नमस्ते, मैं Pari बोल रही हूँ। क्या अभी दो मिनट बात हो सकती है?"))
    t = s.opening()
    assert ag.RECORDING_NOTICE in t.reply and "recording_notice" in t.policy
    s2, _ = session(say("नमस्ते, मैं Pari हूँ। यह call record हो रही है। क्या बात हो सकती है?"))
    assert "recording_notice" not in s2.opening().policy


# ---- every reply is checked, retried once, then replaced ----

@pytest.mark.parametrize("reply, problem", [
    ("पूरा system 2,50,000 रुपये का है।", "number_not_in_facts"),
    ("आपका bill 90% कम हो जाएगा।", "money_claim_not_in_facts"),
    ("आपकी visit confirm हो गई।", "says_confirmed"),
    ("सिर्फ आज limited offer है।", "urgency"),
    ("नमस्ते [customer_name] जी", "placeholder"),
    ("SolarSquare सेarnish बात कर रही हूँ", "glued_scripts"),
    ("{}", "empty"),
    ("zero bill की guarantee है", "guarantee_claim"),
])
def test_a_reply_that_breaks_a_rule_is_flagged(reply, problem):
    assert any(p.startswith(problem) for p in reply_problems(reply, "kitna kharcha?", FACTS[0]["text"]))


def test_ordinary_replies_pass_and_a_number_the_customer_said_may_be_repeated():
    assert reply_problems("आपका monthly bill कितना आता है?", "", "") == []
    assert reply_problems("आपका bill 900 रुपये आता है, ठीक है।", "bill 900 rupaye aata hai", "") == []
    assert reply_problems("एक अच्छा system 25 साल चलता है।", "", FACTS[1]["text"]) == []


def test_a_bad_reply_is_retried_once_with_the_reason_and_the_good_one_is_said():
    s, chat = session(say("सिर्फ 2,50,000 रुपये में लग जाएगा।"), say("exact खर्च visit पर पता चलेगा।"))
    t = s.turn("kitna kharcha aayega?")
    assert t.source == "model" and t.reply == "exact खर्च visit पर पता चलेगा।" and "retried" in t.policy and t.meta["attempts"] == 2
    assert "broke a rule" in chat.asked[1][-1]["content"] and "number_not_in_facts" in chat.asked[1][-1]["content"]
    assert t.meta["attempt_log"][0]["problems"] and t.meta["attempt_log"][1]["problems"] == []


def test_two_bad_replies_are_replaced_by_the_safe_line_and_nothing_the_model_claimed_is_trusted():
    s, _ = session(say("90% बचत होगी", intent="price"), say("90% बचत होगी", intent="price"))
    t = s.turn("kitni bachat hogi?")
    assert t.source == "fallback" and t.reply == ag.SAFE_REPLY and t.problems and t.intent is None and any(p.startswith("replaced:") for p in t.policy)


def test_an_empty_json_answer_counts_as_empty_and_is_retried():
    s, _ = session("{}", say("जी बताइए।"))
    t = s.turn("hello")
    assert t.reply == "जी बताइए।" and "retried" in t.policy


def test_the_model_answer_is_parsed_from_json_fenced_json_or_plain_text():
    assert parse_model_json('{"reply": "hi"}')["reply"] == "hi"
    assert parse_model_json('```json\n{"reply": "hi"}\n```')["reply"] == "hi"
    assert parse_model_json('Sure! {"reply": "hi", "intent": "x"}')["intent"] == "x"
    assert parse_model_json("just words")["reply"] == "just words"
    assert parse_model_json("{}")["reply"] == ""


# ---- what the customer said has to be shown, in their own words ----

def test_a_field_is_kept_only_when_the_customers_words_are_quoted_and_were_really_said():
    ok, rejected = verified_fields({"bill_amount": {"value": 900, "quote": "bill 900 rupaye"}, "meter_status": {"value": "none", "quote": "meter nahi hai"}, "roof_type": 5},
                                   ["ok", "bill 900 rupaye aata hai"])
    assert ok == {"bill_amount": 900} and rejected == ["meter_status", "roof_type"]


def test_the_agent_remembers_verified_fields_and_drops_invented_ones():
    s, _ = session(say("बताइए।", fields={"bill_amount": {"value": 3000, "quote": "bill 3000"}, "meter_status": {"value": "none", "quote": "no meter"}}))
    t = s.turn("mera bill 3000 aata hai")
    assert t.fields == {"bill_amount": 3000} and s.fields == {"bill_amount": 3000} and "field_rejected:meter_status" in t.policy


def test_fields_are_kept_even_when_the_reply_itself_had_to_be_replaced():
    bad = say("पूरा system 2,50,000 का है", fields={"bill_amount": {"value": 3000, "quote": "bill 3000"}})
    s, _ = session(bad, bad)
    t = s.turn("mera bill 3000 hai")
    assert t.source == "fallback" and s.fields == {"bill_amount": 3000}


# ---- qualification is decided by the code's gate rules ----

@pytest.mark.parametrize("fields, status", [
    ({"bill_amount": "3,000", "meter_status": "yes", "property_type": "house", "roof_type": "rcc"}, "qualified"),
    ({"bill_amount": 1000}, "not_qualified"),
    ({"bill_amount": 3000, "meter_status": "none"}, "not_qualified"),
    ({"bill_amount": 3000, "meter_status": "applied"}, "future_follow_up"),
    ({"bill_amount": 3000, "meter_status": "yes", "property_type": "commercial"}, "routed"),
    ({"bill_amount": 3000, "meter_status": "yes", "property_type": "house", "roof_type": "tin_round"}, "not_qualified"),
    ({"bill_amount": 3000, "meter_status": "yes", "property_type": "house", "property_rented": "true", "noc_ok": "false", "roof_type": "rcc"}, "not_qualified"),
    ({"bill_amount": 3000}, "in_progress"),
    ({}, "in_progress"),
])
def test_qualification_follows_the_same_gate_rules_as_a_scripted_call(fields, status):
    assert qualify(fields)["status"] == status


def test_a_lead_that_stops_qualifying_gets_a_kind_closing_on_that_same_turn():
    low = say("और एक बात, meter किसके नाम पर है?", fields={"bill_amount": {"value": 900, "quote": "bill 900"}})
    close = say("ठीक है जी, समय देने के लिए धन्यवाद। हमारी team आगे संपर्क करेगी।")
    s, chat = session(low, close)
    t = s.turn("mera bill 900 hai")
    assert t.gate["status"] == "not_qualified" and t.end_call and "धन्यवाद" in t.reply and any(p.startswith("gate:") for p in t.policy)
    assert "SYSTEM NOTE" in chat.asked[1][-1]["content"] or any("SYSTEM NOTE" in m["content"] for m in chat.asked[1])
    assert s.ended


def test_the_model_cannot_end_the_call_on_a_reply_that_is_not_a_goodbye():
    s, _ = session(say("तो आपका bill कितना आता है?", end_call=True))
    t = s.turn("haan boliye")
    assert not t.end_call and "end_call_ignored" in t.policy and not s.ended


def test_a_customer_who_names_a_callback_time_ends_the_call():
    s, _ = session(say("ठीक है, कल शाम के लिए note कर लिया।", end_call=True, fields={"callback_time": {"value": "kal shaam", "quote": "kal shaam ko call karna"}}))
    t = s.turn("abhi busy hoon, kal shaam ko call karna")
    assert t.end_call and s.ended and "end_call_ignored" not in t.policy


def test_a_real_goodbye_may_end_the_call():
    s, _ = session(say("ठीक है, धन्यवाद। आपका दिन शुभ हो।", end_call=True))
    assert s.turn("nahi chahiye").end_call


# ---- memory, cost and the prompt ----

def test_the_prompt_has_the_instruction_the_facts_the_never_list_and_the_name_rule():
    s, chat = session(say("जी"), lead_name="पंकज")
    s.turn("hello")
    system = chat.asked[0][0]["content"]
    assert "LEAD QUALIFICATION" in system and "[free_visit]" in system and "prices, costs or any rupee amount" in system and "पंकज" in system
    s2, chat2 = session(say("जी"))
    s2.turn("hello")
    assert "placeholder" in chat2.asked[0][0]["content"]


def test_the_agent_remembers_the_call_and_adds_up_what_it_spends():
    s, chat = session(say("एक"), say("दो"))
    s.turn("pehla")
    s.turn("doosra")
    roles = [m["role"] for m in chat.asked[1]]
    assert roles == ["system", "user", "assistant", "user"] and chat.asked[1][1]["content"] == "pehla" and chat.asked[1][2]["content"] == "एक"
    assert s.spent_inr == pytest.approx(2 * (1000 * 10 / 1e6 + 100 * 25 / 1e6))


def test_the_opening_must_use_the_name_the_instruction_gives_the_agent():
    s, chat = session(say("नमस्ते, मैं Harnaaz बोल रही हूँ।"), say("नमस्ते, मैं परी बोल रही हूँ।"))
    t = s.opening()
    assert t.reply.startswith("नमस्ते, मैं परी") and "retried" in t.policy and "wrong_name" in t.meta["attempt_log"][0]["problems"]
    assert s.agent_name == "Pari"


def test_an_instruction_with_no_name_does_not_force_one():
    chat = FakeChat(say("नमस्ते, क्या अभी बात हो सकती है?"))
    s = AgentSession(chat, "You are a polite caller.", FACTS, NEVER)
    assert s.opening().meta["attempts"] == 1 and s.agent_name is None


def test_when_the_openings_keep_breaking_the_rules_the_code_says_a_plain_greeting_with_the_agents_name():
    s, _ = session(say("नमस्ते, मैं अलिशा बोल रही हूँ।"), say("मैं राज़िया हूँ।"), lead_name="पंकज")
    t = s.opening()
    assert t.source == "fallback" and t.reply.startswith("नमस्ते पंकज जी। मैं Pari बोल रही हूँ।") and ag.RECORDING_NOTICE in t.reply and ag.SAFE_REPLY not in t.reply


def test_the_prompt_tells_the_model_its_name():
    s, chat = session(say("नमस्ते, मैं Pari हूँ।"))
    s.opening()
    assert "YOUR NAME IS Pari" in chat.asked[0][0]["content"]
