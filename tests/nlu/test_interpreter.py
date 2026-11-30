import json
import time
from types import SimpleNamespace

import pytest

from voice_agent.nlu.interpreter import Interpreter, validate
from voice_agent.nlu.types import Intent, Sentiment

FAQ = {"visit_free": "Is the visit free", "monsoon": "Works in monsoon"}


def make_record(stage="bill", fields=None):
    turns = [
        SimpleNamespace(speaker="bot", text="आपका bill कितना आता है?"),
        SimpleNamespace(speaker="customer", text="hmm"),
    ]
    return SimpleNamespace(stage=stage, fields=fields or {}, turns=turns)


def test_valid_json_parsed():
    raw = json.dumps({
        "intent": "answer", "fields": {"bill_amount": 3000, "discom": "MSEDCL"},
        "sentiment": "positive", "faq_id": None, "ack": "Achha, teen hazaar ka bill.",
    })
    r = validate(raw)
    assert r.intent == Intent.ANSWER and r.source == "llm"
    assert r.fields == {"bill_amount": 3000, "discom": "MSEDCL"}
    assert r.sentiment == Sentiment.POSITIVE and r.ack.startswith("Achha")


async def test_prompt_states_range_and_script_rules():
    seen = []

    def chat(messages):
        seen.append(messages)
        return "{}"

    await Interpreter(chat, FAQ)("x", make_record())
    system = seen[0][0]["content"]
    assert "lower bound" in system and "2-3 hazaar" in system
    assert "Devanagari" in system and "Latin" in system


async def _system_prompt():
    seen = []

    def chat(messages):
        seen.append(messages)
        return "{}"

    await Interpreter(chat, FAQ)("x", make_record(fields={"bill_amount": 3000}))
    return seen[0][0]["content"]


async def test_prompt_faq_only_when_clearly_about_topic():
    p = await _system_prompt()
    assert "clearly about exactly one of these topics" in p and "faq_id is null" in p


async def test_prompt_harassment_is_dnc():
    p = await _system_prompt()
    assert "complain about being called" in p and "kitni baar phone karoge" in p and "pareshan kar diya" in p


async def test_prompt_only_fields_from_this_reply():
    p = await _system_prompt()
    assert "ONLY the fields the customer stated in THIS reply" in p
    assert "Never repeat fields listed under" in p and "never infer a field" in p


async def test_prompt_will_apply_only_for_future_application():
    p = await _system_prompt()
    assert '"will_apply" only if the customer says they WILL apply' in p
    assert 'never "will_apply"' in p


async def test_prompt_keeps_customers_own_words():
    p = await _system_prompt()
    assert "For timeline, city and discom keep the customer's own words" in p
    assert "do not translate" in p


async def test_prompt_polite_refusal_is_not_interested_unless_later_time():
    p = await _system_prompt()
    assert "filhaal rehne dijiye" in p and "abhi zaroorat nahi" in p
    assert 'is "not_interested", unless' in p and 'makes it "callback"' in p


async def test_prompt_no_invented_numbers():
    p = await _system_prompt()
    assert "If the customer gave no number, omit" in p and "never invent a number" in p


async def test_prompt_acks_for_valid_answers_but_not_refusals_or_complaints():
    p = await _system_prompt()
    assert "for most valid answers, a short natural acknowledgment of at most 4 words" in p
    assert "Never repeat the customer's own sentence" in p
    assert "echoes the key" in p and "अच्छा, तीन हज़ार" in p
    assert "Use null for refusals, complaints, do-not-call" in p
    assert "otherwise null or" not in p  # the old wording that made the model drop acks


async def test_prompt_recognises_are_you_ai_questions():
    p = await _system_prompt()
    assert "AI, robot, computer, bot or a recording machine" in p
    assert 'the intent is "question" and faq_id is "are_you_ai"' in p


async def test_errors_counted_for_failures_but_not_for_real_other():
    ok = Interpreter(lambda m: '{"intent": "other"}', FAQ)
    await ok("hmm", make_record())
    assert ok.errors == 0

    for reply in ["sorry", "{}", '{"intent": "dance"}']:
        bad = Interpreter(lambda m, r=reply: r, FAQ)
        await bad("x", make_record())
        assert bad.errors == 1, reply

    def boom(m):
        raise RuntimeError("400")

    broken = Interpreter(boom, FAQ)
    await broken("x", make_record())
    assert broken.errors == 1

    slow = Interpreter(lambda m: (time.sleep(0.3), "{}")[1], FAQ, timeout_s=0.05)
    await slow("x", make_record())
    assert slow.errors == 1


def test_sarvam_chat_omits_reasoning_effort(monkeypatch):
    import voice_agent.nlu.interpreter as mod

    calls = []

    class FakeClient:
        def __init__(self, **kw):
            self.chat = SimpleNamespace(completions=self._completions)

        def _completions(self, **kw):
            calls.append(kw)
            return SimpleNamespace(choices=[SimpleNamespace(message=SimpleNamespace(content="{}"))])

    import sarvamai

    monkeypatch.setattr(sarvamai, "SarvamAI", FakeClient)
    chat = mod.sarvam_chat(SimpleNamespace(sarvam_api_key="x"))
    assert chat([{"role": "user", "content": "hi"}]) == "{}"
    assert "reasoning_effort" not in calls[0]  # "none" is a 400 and "low" returns empty replies
    assert calls[0]["response_format"] == {"type": "json_object"}


def test_unknown_fields_and_bad_values_dropped():
    raw = json.dumps({"intent": "answer", "fields": {
        "roof_type": "marble", "foo": 1, "bill_amount": "3000", "slot": "2",
        "noc_ok": "maybe", "pincode": "12", "meter_status": "self", "roof_area_sqft": True,
    }})
    r = validate(raw)
    assert r.fields == {"bill_amount": 3000, "slot": 2, "meter_status": "self"}


def test_lists_and_dicts_are_dropped_for_every_field_type_without_raising():
    # one field per domain kind: enum (set of str), enum of ints (slot), int, bool, str, pincode
    bad_values = [["society"], {"a": 1}, ["rcc", "tin_square"], [], {}, [3000], [True], None, [[1]]]
    for field in ["property_type", "slot", "bill_amount", "noc_ok", "city", "pincode", "meter_status"]:
        for bad in bad_values:
            r = validate(json.dumps({"intent": "answer", "fields": {field: bad, "discom": "MSEDCL"}}))
            assert field not in r.fields, (field, bad)
            assert r.fields == {"discom": "MSEDCL"} and r.intent == Intent.ANSWER


def test_validate_never_raises_on_odd_shapes():
    for raw in ['{"intent": ["answer"], "fields": [1, 2]}', '{"intent": {"a": 1}, "fields": "x"}',
                '{"intent": "answer", "fields": {"slot": [1, 2]}, "sentiment": ["neutral"], "faq_id": ["x"], "ack": ["y"]}',
                '[1, 2]', '"text"', "null", "42", '{"intent": "answer", "fields": {"bill_amount": 1e999}}']:
        r = validate(raw)  # must not raise
        assert r.source == "llm" and isinstance(r.fields, dict)


def test_invalid_json_becomes_other():
    r = validate("sorry")
    assert r.intent == Intent.OTHER and r.fields == {} and r.source == "llm"


def test_fenced_json_and_unknown_intent():
    r = validate('```json\n{"intent": "dance", "fields": {"city": "Pune"}}\n```')
    assert r.intent == Intent.OTHER and r.fields == {"city": "Pune"}


async def test_timeout_becomes_other():
    def slow(messages):
        time.sleep(0.5)
        return "{}"

    interp = Interpreter(slow, FAQ, timeout_s=0.05)
    r = await interp("hello", make_record())
    assert r.intent == Intent.OTHER and interp.errors == 1 and interp.retries == 1


async def test_chat_exception_becomes_other():
    def boom(messages):
        raise RuntimeError("api down")

    r = await Interpreter(boom, FAQ)("hello", make_record())
    assert r.intent == Intent.OTHER


async def test_prompt_contains_stage_and_faq_ids():
    seen = []

    def chat(messages):
        seen.append(messages)
        return json.dumps({"intent": "question", "faq_id": "monsoon"})

    r = await Interpreter(chat, FAQ)("barish mein chalega?", make_record(fields={"bill_amount": 3000}))
    text = "\n".join(m["content"] for m in seen[0])
    assert "bill" in text and "visit_free" in text and "monsoon" in text
    assert "आपका bill कितना आता है?" in text and "barish mein chalega?" in text
    assert "3000" in text and "roof_type" in text
    assert r.faq_id == "monsoon"


async def test_unknown_faq_id_dropped():
    r = await Interpreter(lambda m: '{"intent":"question","faq_id":"made_up"}', FAQ)("x", make_record())
    assert r.faq_id is None


@pytest.mark.live
async def test_live_hinglish_bill():
    from voice_agent.config import load_settings
    from voice_agent.nlu.interpreter import sarvam_chat

    interp = Interpreter(sarvam_chat(load_settings()), FAQ, timeout_s=10)
    times = []
    for _ in range(5):
        t = time.perf_counter()
        r = await interp("bill toh around teen hazaar aata hai MSEDCL ka", make_record())
        times.append(1000 * (time.perf_counter() - t))
    print("llm ms:", sorted(times))
    assert interp.errors == 0  # a silent API failure (swallowed as OTHER) must not pass
    assert r.fields.get("bill_amount") == 3000 and "MSEDCL" in r.fields.get("discom", "")


async def test_reply_cut_off_by_max_tokens_is_an_error_even_if_it_parses():
    def chat(messages):
        return '{"intent": "answer", "fields": {"bill_amount": 3000}}'

    chat.last_meta = {"finish_reason": "length", "prompt_tokens": 700, "completion_tokens": 300,
                      "reasoning_tokens": 290}
    interp = Interpreter(chat, FAQ)
    r = await interp("teen hazaar", make_record())
    assert r.intent == Intent.OTHER and r.fields == {} and interp.errors == 1 and interp.retries == 1
    d = interp.diagnostics()  # both attempts were cut off
    assert d["finish_reasons"] == {"length": 2} and d["tokens"]["reasoning_tokens"] == 580


async def test_diagnostics_count_finish_reasons_and_tokens():
    def chat(messages):
        chat.last_meta = {"finish_reason": "stop", "prompt_tokens": 700, "completion_tokens": 40,
                          "reasoning_tokens": 0}
        return '{"intent": "answer"}'

    interp = Interpreter(chat, FAQ)
    for _ in range(3):
        await interp("x", make_record())
    assert interp.errors == 0
    assert interp.diagnostics() == {"errors": 0, "retries": 0, "finish_reasons": {"stop": 3},
                                    "tokens": {"prompt_tokens": 2100, "completion_tokens": 120, "reasoning_tokens": 0}}


def test_sarvam_chat_records_finish_reason_and_usage(monkeypatch):
    import sarvamai

    import voice_agent.nlu.interpreter as mod

    class FakeClient:
        def __init__(self, **kw):
            self.chat = SimpleNamespace(completions=lambda **kw: SimpleNamespace(
                choices=[SimpleNamespace(finish_reason="length", message=SimpleNamespace(content='{"a'))],
                usage=SimpleNamespace(prompt_tokens=5, completion_tokens=300,
                                      completion_tokens_details=SimpleNamespace(reasoning_tokens=299))))

    monkeypatch.setattr(sarvamai, "SarvamAI", FakeClient)
    chat = mod.sarvam_chat(SimpleNamespace(sarvam_api_key="x"))
    assert chat([{"role": "user", "content": "hi"}]) == '{"a'
    assert chat.last_meta["finish_reason"] == "length" and chat.last_meta["reasoning_tokens"] == 299
    assert chat.last_meta["prompt_tokens"] == 5 and chat.last_meta["completion_tokens"] == 300


async def test_invalid_reply_is_retried_once_and_a_good_second_reply_counts_as_no_error():
    replies = iter(["{}", '{"intent": "answer", "fields": {"bill_amount": 3000}}'])
    interp = Interpreter(lambda m: next(replies), FAQ, timeout_s=2.0)
    r = await interp("teen hazaar", make_record())
    assert r.fields == {"bill_amount": 3000} and interp.errors == 0 and interp.retries == 1


async def test_two_invalid_replies_count_one_error_and_give_other():
    calls = []

    def chat(messages):
        calls.append(1)
        return "{}"

    interp = Interpreter(chat, FAQ, timeout_s=2.0)
    r = await interp("x", make_record())
    assert r.intent == Intent.OTHER and interp.errors == 1 and interp.retries == 1 and len(calls) == 2


async def test_no_retry_when_the_turn_budget_is_nearly_spent_or_on_exceptions():
    calls = []

    def slowish(messages):
        calls.append(1)
        time.sleep(0.15)
        return "{}"

    interp = Interpreter(slowish, FAQ, timeout_s=0.3)  # < 0.3 s left after the first attempt
    await interp("x", make_record())
    assert len(calls) == 1 and interp.errors == 1 and interp.retries == 0

    boom_calls = []

    def boom(messages):
        boom_calls.append(1)
        raise RuntimeError("api down")

    broken = Interpreter(boom, FAQ, timeout_s=2.0)
    await broken("x", make_record())
    assert len(boom_calls) == 1 and broken.errors == 1  # an API error is not retried


async def test_cut_off_reply_is_retried_too():
    state = {"n": 0}

    def chat(messages):
        state["n"] += 1
        chat.last_meta = {"finish_reason": "length" if state["n"] == 1 else "stop", "completion_tokens": 9}
        return '{"intent": "answer"}'

    interp = Interpreter(chat, FAQ, timeout_s=2.0)
    r = await interp("x", make_record())
    assert r.intent == Intent.ANSWER and interp.errors == 0 and interp.retries == 1


async def test_a_latency_spike_is_retried_once_with_a_fresh_budget():
    state = {"n": 0}

    def chat(messages):
        state["n"] += 1
        if state["n"] == 1:
            time.sleep(0.3)  # the spike
        return '{"intent": "answer", "fields": {"property_type": "society"}}'

    interp = Interpreter(chat, FAQ, timeout_s=0.1)
    r = await interp("society mein flat hai", make_record())
    assert r.fields == {"property_type": "society"} and interp.errors == 0 and interp.retries == 1


async def test_prompt_roof_guidance_dhalai_is_rcc_and_rbc_needs_brick():
    p = await _system_prompt()
    for word in ["dhalai", "dhalwayi", "ढलाई", "lenter", "slab", "sariya", "concrete"]:
        assert word in p
    assert 'all\n  mean "rcc"' in p
    assert 'Brick or girder roofs (ईंट, eent, brick, गाटर, गार्डर, पट्टी) are "rbc"' in p
    assert 'A bare "pakki" with no\n  other word is "pakki" (not rcc)' in p
    assert "If you are not sure of the roof type, omit roof_type" in p


async def test_prompt_ack_script_rule_has_a_wrong_and_right_example():
    p = await _system_prompt()
    assert "Devanagari script" in p and "never romanised Hindi" in p
    assert 'Wrong: "अच्छा, chhat dhalwayi thi"' in p and 'Right: "अच्छा, छत ढलवाई थी"' in p


def test_has_romanised_hindi():
    from voice_agent.nlu.interpreter import has_romanised_hindi

    for ack in ["अच्छा, chhat dhalwayi thi", "teen hazaar", "अच्छा, ghar mein meter hai", "haan ji"]:
        assert has_romanised_hindi(ack), ack
    for ack in ["अच्छा, तीन हज़ार bill", "अच्छा, Pune में MSEDCL", "ठीक है, roof RCC है", "ok", "जी, slot ठीक है",
                "अच्छा, 3000", "बढ़िया"]:
        assert not has_romanised_hindi(ack), ack


async def test_romanised_ack_is_dropped_but_the_answer_is_kept():
    reply = json.dumps({"intent": "answer", "fields": {"roof_type": "rcc"}, "ack": "अच्छा, chhat dhalwayi thi"})
    r = await Interpreter(lambda m: reply, FAQ)("ghar banwaya tha tab chhat dhalwayi thi", make_record(stage="roof_type"))
    assert r.ack is None and r.fields == {"roof_type": "rcc"}  # no ack: the controller uses a pooled one

    good = json.dumps({"intent": "answer", "fields": {"bill_amount": 3000}, "ack": "अच्छा, तीन हज़ार bill"})
    r = await Interpreter(lambda m: good, FAQ)("teen hazaar", make_record())
    assert r.ack == "अच्छा, तीन हज़ार bill"


def test_ack_post_check_drops_wordy_or_parroting_acks():
    from voice_agent.nlu.interpreter import ack_is_too_long_or_parrot as bad

    heard = "जब आप visit करेंगे तब देखेंगे"
    assert bad("जब आप visit करेंगे तब देखेंगे", heard)  # the real parrot: 6 words
    assert bad("अच्छा, तीन हज़ार का bill आता है", "teen hazaar")  # more than 4 words
    assert bad("जब आप visit करेंगे", heard)  # 4 words, all of them the customer's
    assert bad("आप visit करेंगे", heard)  # 3 shared of 3
    assert not bad("अच्छा, तीन हज़ार", "तीन हज़ार रुपये आता है")  # a short echo of the key value is wanted
    assert not bad("अच्छा, 3000", "3000")
    assert not bad("बढ़िया, Pune", "Pune mein hai")
    assert not bad("अच्छा जी", "haan ji")


async def test_parroted_ack_is_dropped_but_fields_kept():
    utterance = "जब आप visit करेंगे तब देखेंगे"
    reply = json.dumps({"intent": "answer", "fields": {"permission": True}, "ack": utterance})
    r = await Interpreter(lambda m: reply, FAQ)(utterance, make_record(stage="interest"))
    assert r.ack is None and r.fields == {"permission": True}


async def test_prompt_explains_repeat_intent():
    p = await _system_prompt()
    assert "repeat" in p.split("one of ", 1)[1].split("\n", 1)[0]  # listed among the allowed intents
    assert 'Use "repeat" if the customer asks to hear the question again or says they did not understand' in p
    for phrase in ["क्या बोला आपने?", "phir se boliye", "samjha nahi"]:
        assert phrase in p
    assert 'never "question" or a faq_id for these' in p


async def test_prompt_objection_rules_and_refusals_stay_refusals():
    p = await _system_prompt()
    assert 'Use "objection" when the customer raises a concern that could be answered' in p
    assert "fields.objection_type" in p and "mehenga hoga" in p
    for kind in ["price", "monsoon", "maintenance", "roof_safety", "think_later", "ask_family", "competitor",
                 "trust", "not_interested"]:
        assert f'"{kind}"' in p, kind
    assert 'An objection\n  is NOT a refusal: a flat "bilkul nahi chahiye" stays "not_interested"' in p
    assert '"call mat karo" or any\n  request not to be called again stays "dnc"' in p
    assert "objection" in p.split("one of ", 1)[1].split("\n", 1)[0]  # listed among the intents


async def test_prompt_preferred_day_keeps_the_customers_words():
    p = await _system_prompt()
    assert "preferred_day" in p and "fields.preferred_day" in p
    assert "exactly as they said it, in their own words" in p and "do not\n  translate it or turn it into a date" in p


async def test_prompt_bridge_rules():
    p = await _system_prompt()
    assert '"bridge": ...' in p
    assert "at most 10 words of natural Hinglish that connect what the customer just said" in p
    assert "Use either ack or bridge, never both" in p and "Devanagari for Hindi, Latin for English" in p


def test_objection_reply_is_parsed_with_type_and_day_and_bridge():
    raw = json.dumps({"intent": "objection", "fields": {"objection_type": "price", "preferred_day": "parso"},
                      "sentiment": "neutral", "faq_id": None, "ack": None, "bridge": "ठीक है, तो आगे बढ़ते हैं"})
    r = validate(raw)
    assert r.intent == Intent.OBJECTION and r.fields == {"objection_type": "price", "preferred_day": "parso"}
    assert r.bridge == "ठीक है, तो आगे बढ़ते हैं"


def test_bad_objection_type_and_non_scalar_day_are_dropped():
    for bad_type in ["expensive", ["price"], {"a": 1}, 5, None]:
        r = validate(json.dumps({"intent": "objection", "fields": {"objection_type": bad_type}}))
        assert r.fields == {}, bad_type
    r = validate(json.dumps({"intent": "answer", "fields": {"preferred_day": ["kal"]}}))
    assert r.fields == {}


async def test_bridge_filters_length_script_and_parroting_and_ack_never_comes_with_it():
    def reply(bridge, ack=None):
        return json.dumps({"intent": "answer", "fields": {"bill_amount": 3000}, "ack": ack, "bridge": bridge})

    async def run(bridge, ack=None, text="teen hazaar aata hai"):
        return await Interpreter(lambda m: reply(bridge, ack), FAQ)(text, make_record())

    good = "ठीक है, तो अब meter की बात करते हैं"
    assert (await run(good)).bridge == good
    assert (await run("ठीक है, तो अब आपके घर के meter की बात आराम से करते हैं जी")).bridge is None  # > 10 words
    assert (await run("achha ji ab meter ki baat karte hain")).bridge is None  # romanised Hindi
    sentence = "जब आप visit करेंगे तब देखेंगे"
    assert (await run(sentence, text=sentence)).bridge is None  # parroting
    both = await run(good, ack="अच्छा, तीन हज़ार")
    assert both.bridge == good and both.ack is None  # never both
    only_ack = await run(None, ack="अच्छा, तीन हज़ार")
    assert only_ack.ack == "अच्छा, तीन हज़ार" and only_ack.bridge is None
    ack_survives_bad_bridge = await run("achha ji ab meter", ack="अच्छा, तीन हज़ार")
    assert ack_survives_bad_bridge.ack == "अच्छा, तीन हज़ार" and ack_survives_bad_bridge.bridge is None


async def test_prompt_bill_over_1500_only_from_explicit_comparison_never_false_from_vague_words():
    p = await _system_prompt()
    assert "bill_over_1500: set it only from an explicit comparison with 1500" in p
    assert '"1500 se zyada"' in p and "or from an actual amount" in p
    assert 'Vague wording such as "bill zyada", "mehenga" or "bahut aata' in p
    assert "means omit it, or true if they clearly say the bill is high" in p
    assert "Never false from vague wording" in p


async def test_prompt_high_electricity_bill_is_not_a_price_objection():
    p = await _system_prompt()
    assert "A complaint that the ELECTRICITY BILL is high or expensive" in p
    assert "bijli ka bill bahut mehenga aata hai" in p
    assert 'is\n  NOT a price objection: "price" means the cost of SOLAR' in p
    assert 'return intent "answer" with\n  no bill fields unless an amount or a comparison was given' in p
    assert "जी, समझ सकती हूँ" in p and "never a claim about savings" in p


async def test_prompt_timeline_think_later_and_objection_questions():
    p = await _system_prompt()
    assert 'At the timeline stage, "sochenge", "diwali ke baad dekhenge" and "agle saal" are timeline answers' in p
    assert 'not "callback" and not "think_later"' in p
    assert '"thoda time dijiye sochne ke liye" and "main sochkar call karunga" are "objection" with objection_type' in p
    assert '"think_later", not "callback"' in p
    assert 'A question that voices a concern ("panels ko saaf kaun karega"' in p
    assert 'is intent "objection" with the matching objection_type (maintenance, trust), not "question"' in p
    assert 'Never return intent "objection" without fields.objection_type' in p


async def test_objection_without_a_type_is_invalid_and_becomes_other():
    for fields in [{}, {"objection_type": "expensive"}, {"objection_type": ["price"]}]:
        r = validate(json.dumps({"intent": "objection", "fields": fields}))
        assert r.intent == Intent.OTHER
    from voice_agent.nlu.interpreter import _validate

    assert _validate(json.dumps({"intent": "objection", "fields": {}}))[1] is False
    assert _validate(json.dumps({"intent": "objection", "fields": {"objection_type": "price"}}))[1] is True

    replies = iter([json.dumps({"intent": "objection", "fields": {}}),
                    json.dumps({"intent": "objection", "fields": {"objection_type": "maintenance"}})])
    interp = Interpreter(lambda m: next(replies), FAQ, timeout_s=2.0)
    r = await interp("panels ko saaf kaun karega", make_record())
    assert r.intent == Intent.OBJECTION and r.fields == {"objection_type": "maintenance"}
    assert interp.errors == 0 and interp.retries == 1  # the retry fixed it


async def test_prompt_explains_dont_know_complaint_hold_and_issue():
    p = await _system_prompt()
    assert 'Use "dont_know" when the customer says they do not know the answer' in p and "pata nahi" in p
    assert "that is an answer, not noise" in p
    assert 'Use "complaint" when the customer is annoyed at the call or at the questions' in p
    assert "it is not a refusal, and not \"dnc\" unless they ask not to be called" in p
    assert 'Use "hold" when the customer asks you to wait while they look for something' in p
    assert "they have not answered yet" in p
    assert 'Use "issue" when an existing customer reports a problem with an installed system' in p


def test_the_new_intents_parse_when_the_enum_has_them():
    from voice_agent.nlu.types import Intent

    for name in ["dont_know", "complaint", "hold", "issue"]:
        if name in {i.value for i in Intent}:
            assert validate(json.dumps({"intent": name})).intent == Intent(name)


# ---- few-shot hints from the objections library --------------------------------------------------------------

class FakeLibrary:
    def __init__(self, items=None, fail=False):
        self.items, self.fail, self.calls = items or [], fail, []

    def similar(self, text, k=5):
        self.calls.append((text, k))
        if self.fail:
            raise RuntimeError("library down")
        return self.items


def hint(text, type="price", kind="example", status="approved"):
    return {"id": text, "text": text, "type": type, "kind": kind, "status": status}


async def _prompt_with(library, text="mehenga hoga na"):
    seen = []

    def chat(messages):
        seen.append(messages)
        return json.dumps({"intent": "objection", "fields": {"objection_type": "price"}})

    await Interpreter(chat, FAQ, library=library)(text, make_record())
    return seen[0][0]["content"]


async def test_approved_examples_become_compact_hints_in_the_prompt():
    lib = FakeLibrary([hint("bahut mehenga hai", "price"), hint("barish mein kaam karega?", "monsoon"),
                       hint("kaun saaf karega", "maintenance")])
    p = await _prompt_with(lib)
    assert lib.calls == [("mehenga hoga na", 5)]  # asked for the 5 closest to this remark
    assert "Approved examples of similar remarks (hints, not rules):" in p
    assert '- "bahut mehenga hai" -> intent objection, objection_type price' in p
    assert '- "barish mein kaam karega?" -> intent objection, objection_type monsoon' in p
    assert p.index("Accuracy rules") < p.index("Approved examples") < p.rindex("Already collected:")


async def test_at_most_five_approved_examples_and_nothing_unapproved_or_not_an_example():
    items = [hint(f"example number {i}", "price") for i in range(8)]
    items.insert(0, hint("a suggested one", status="suggested"))
    items.insert(1, hint("a look-alike", kind="negative"))
    items.insert(2, hint("a rebuttal text", kind="rebuttal"))
    p = await _prompt_with(FakeLibrary(items))
    shown = [l for l in p.splitlines() if l.startswith('- "') and "objection_type" in l]
    assert len(shown) == 5 and shown[0].startswith('- "example number 0"')
    assert "a suggested one" not in p and "a look-alike" not in p and "a rebuttal text" not in p


async def test_hints_are_compact_one_line_and_cannot_break_the_prompt():
    nasty = hint('bahut  "mehenga"\nhai ' + "x" * 300 + " {name} {stage}", "price")
    p = await _prompt_with(FakeLibrary([nasty]))
    line = next(l for l in p.splitlines() if l.startswith('- "bahut'))
    assert len(line) < 160 and '"mehenga"' not in line and "'mehenga'" in line  # quotes softened, cut short
    assert "\n" not in line and "  " not in line.split("->")[0]


async def test_no_hint_section_without_a_library_or_when_nothing_matches_or_it_fails():
    for lib in [None, FakeLibrary([]), FakeLibrary([hint("x", status="suggested")]), FakeLibrary(fail=True)]:
        p = await _prompt_with(lib)
        assert "Approved examples" not in p and "Accuracy rules" in p  # the normal prompt, intact
    r = await Interpreter(lambda m: '{"intent": "answer"}', FAQ, library=FakeLibrary(fail=True))("x", make_record())
    assert r.intent == Intent.ANSWER  # a failing library does not fail the turn


# ---- Q&A topics from the library join the FAQ list -----------------------------------------------------------

class QaLibrary(FakeLibrary):
    def __init__(self, topics, fail=False):
        super().__init__()
        self.topics, self.fail_index = topics, fail

    def question_index(self):
        if self.fail_index:
            raise RuntimeError("index down")
        return self.topics


async def test_library_question_topics_are_merged_into_the_faq_list_in_the_prompt():
    lib = QaLibrary({"battery_needed": "battery_needed: battery चाहिए क्या", "net_metering": "net_metering: net meter क्या है"})
    p = await _prompt_with(lib)
    assert "  - battery_needed: battery_needed: battery चाहिए क्या" in p
    assert "  - net_metering: net_metering: net meter क्या है" in p
    assert "  - visit_free: Is the visit free" in p and "  - monsoon: Works in monsoon" in p  # the fixed FAQ ids stay


async def test_a_bare_topic_from_the_bank_is_accepted_and_unknown_ones_are_still_dropped():
    lib = QaLibrary({"battery_needed": "battery chahiye?"})
    for reply_topic, expected in [("battery_needed", "battery_needed"), ("monsoon", "monsoon"), ("made_up", None)]:
        r = await Interpreter(lambda m, t=reply_topic: json.dumps({"intent": "question", "faq_id": t}), FAQ,
                              library=lib)("batter chahiye", make_record())
        assert r.faq_id == expected, reply_topic


async def test_an_id_in_both_keeps_the_fixed_faq_description_and_a_bad_index_changes_nothing():
    p = await _prompt_with(QaLibrary({"monsoon": "monsoon: from the bank"}))
    assert "  - monsoon: Works in monsoon" in p and "from the bank" not in p
    for lib in [QaLibrary({}, fail=True), QaLibrary({}), None, FakeLibrary()]:  # FakeLibrary has no question_index
        p = await _prompt_with(lib)
        assert "  - visit_free: Is the visit free" in p
    r = await Interpreter(lambda m: json.dumps({"intent": "question", "faq_id": "visit_free"}), FAQ,
                          library=QaLibrary({}, fail=True))("x", make_record())
    assert r.faq_id == "visit_free"  # a failing index does not fail the turn


async def test_prompt_hurry_with_consent_is_a_busy_answer_not_an_objection():
    p = " ".join((await _system_prompt()).split())
    assert 'A hurry remark that still agrees to talk ("ठीक है बोलिए पर जल्दी", "time नहीं है ज़्यादा")' in p
    assert 'is intent "answer" with fields.consent true and sentiment "busy"' in p
    assert 'it is NOT an objection and not a callback' in p


async def test_prompt_proceed_signals_are_answers_not_questions():
    p = " ".join((await _system_prompt()).split())
    assert '"क्या पूछना है", "पूछिए" and "बोलिए जल्दी" are a signal to go ahead' in p
    assert 'intent "answer" with consent or permission true (whichever the current question needs), not a "question"' in p


async def test_prompt_answer_plus_question_returns_the_question_with_the_fields():
    p = " ".join((await _system_prompt()).split())
    assert "If one reply holds both an answer or consent AND a question" in p
    assert 'return intent "question" together with the fields; the controller handles both' in p


async def test_prompt_extracts_every_volunteered_fact_and_defines_slot_pref():
    p = " ".join((await _system_prompt()).split())
    assert "Extract ALL the facts the customer volunteers, whatever the current stage is" in p
    for fact in ["bill", "meter", "roof type and area", "property", "city", "pincode", "DISCOM", "timeline", "a slot preference"]:
        assert fact in p.split("Extract ALL the facts")[1].split("For timeline")[0], fact
    assert "slot_pref is the day (tomorrow or a named day) plus the part of the day (morning, afternoon or evening)" in p


async def test_slot_pref_is_kept_when_the_domain_has_it_and_dropped_when_it_does_not():
    from voice_agent.nlu.types import FIELD_DOMAINS

    r = validate(json.dumps({"intent": "answer", "fields": {"slot_pref": "kal shaam"}}))
    if "slot_pref" in FIELD_DOMAINS:  # Track A adds it; the validation then keeps a plain string
        assert r.fields == {"slot_pref": "kal shaam"}
    else:
        assert r.fields == {}
    assert validate(json.dumps({"intent": "answer", "fields": {"slot_pref": ["kal"]}})).fields == {}


async def test_prompt_refusals_are_about_solar_not_about_the_bots_style_and_side_remarks_are_other():
    p = " ".join((await _system_prompt()).split())
    assert 'A refusal must be about solar, the visit or the calls' in p
    assert 'a "नहीं" about how the bot speaks (its pronunciation, pace or voice) is never a refusal' in p
    assert 'A remark made to someone else in the room, or an exclamation, is "other"' in p


async def test_prompt_feedback_rule_appears_exactly_when_the_intent_exists():
    from voice_agent.nlu.types import Intent

    p = " ".join((await _system_prompt()).split())
    has_enum = any(i.value == "feedback" for i in Intent)
    rule = 'Use "feedback" when the customer comments on how the bot speaks'
    if has_enum:
        assert rule in p and "आपका pronunciation गलत है" in p
        assert "put any answer fields from the same reply in fields as well" in p
        assert "feedback" in p.split("one of ", 1)[1].split("\n", 1)[0]  # listed among the intents
    else:
        assert rule not in p  # never describe an intent the code would reject


def test_the_feedback_rule_text_is_ready_for_when_the_intent_arrives():
    from voice_agent.nlu.interpreter import FEEDBACK_RULE

    flat = " ".join(FEEDBACK_RULE.split())
    assert 'Use "feedback" when the customer comments on how the bot speaks (pronunciation, pace, voice or style' in flat
    assert "put any answer fields from the same reply in fields as well" in flat


async def test_prompt_tells_acks_to_write_bill_in_devanagari():
    p = " ".join((await _system_prompt()).split())
    assert 'Write "bill" as बिल.' in p
