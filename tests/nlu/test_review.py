import json
from types import SimpleNamespace

from voice_agent.nlu.review import (
    LISTS, MAX_ITEMS, OBJECTION_TYPES, count_suggestions, empty_review, review_transcript, validate_review,
)

TURNS = [
    {"speaker": "bot", "text": "आपका bill कितना आता है?", "line_id": "ask_bill"},          # 0
    {"speaker": "customer", "text": "bill bahut mehenga aata hai", "line_id": None},        # 1
    {"speaker": "bot", "text": "समझ सकती हूँ जी.", "line_id": "rebuttal_price"},            # 2
    {"speaker": "customer", "text": "panels ko saaf kaun karega", "line_id": None},         # 3
    {"speaker": "bot", "text": "और छत कैसी है?", "line_id": "ask_roof_type"},               # 4
    {"speaker": "customer", "text": "mera number 9876543210 hai, Pankaj bol raha hoon", "line_id": None},  # 5
    {"speaker": "customer", "text": "barish mein kaam karega kya", "line_id": None},        # 6
    {"speaker": "customer", "text": "ghar mein pooch ke batata hoon", "line_id": None},     # 7
]
DETECTED = {1: "objection:price", 3: "question", 5: "answer", 6: "objection:price", 7: "answer"}


def fake_chat(reply):
    def chat(messages):
        chat.messages = messages
        return reply if isinstance(reply, str) else json.dumps(reply)
    return chat


GOOD = {
    "missed": [{"turn_index": 3, "suggested_type": "maintenance", "reason": "asked who cleans the panels"},
               {"turn_index": 7, "suggested_type": "ask_family", "reason": "wants to discuss with family"}],
    "mislabeled": [{"turn_index": 6, "suggested_type": "monsoon", "reason": "asked about rain, not price"}],
    "false_alarms": [{"turn_index": 1, "reason": "complaint about the electricity bill, not about solar"}],
    "unanswered_questions": [{"turn_index": 3, "topic": "panel cleaning", "reason": "no answer was given"}],
}


def test_a_good_review_comes_back_in_exactly_the_four_lists_with_real_text_and_detected():
    review = review_transcript(fake_chat(GOOD), TURNS, DETECTED)
    assert list(review) == list(LISTS)
    assert review["missed"][0] == {"turn_index": 3, "text": "panels ko saaf kaun karega",
                                   "suggested_type": "maintenance", "reason": "asked who cleans the panels"}
    assert review["mislabeled"] == [{"turn_index": 6, "text": "barish mein kaam karega kya",
                                     "detected": "objection:price", "suggested_type": "monsoon",
                                     "reason": "asked about rain, not price"}]
    assert review["false_alarms"] == [{"turn_index": 1, "text": "bill bahut mehenga aata hai",
                                       "detected": "objection:price",
                                       "reason": "complaint about the electricity bill, not about solar"}]
    assert review["unanswered_questions"] == [{"turn_index": 3, "text": "panels ko saaf kaun karega",
                                               "topic": "panel_cleaning", "reason": "no answer was given"}]
    assert count_suggestions(review) == 5


def test_junk_replies_give_an_empty_result_and_never_raise():
    for reply in ["sorry I cannot", "", "[]", "null", "42", '{"missed": "oops"}', '{"missed": [1, "x", null]}',
                  '{"a": ', json.dumps({"missed": {"turn_index": 3}})]:
        review = review_transcript(fake_chat(reply), TURNS, DETECTED)
        assert review == empty_review(), reply

    def boom(messages):
        raise RuntimeError("api down")

    assert review_transcript(boom, TURNS, DETECTED) == empty_review()
    assert review_transcript(fake_chat(GOOD), [], {}) == empty_review()  # no transcript: nothing can be pointed at


def test_malformed_items_are_dropped_and_good_ones_kept():
    data = {"missed": [
        {"turn_index": 3, "suggested_type": "maintenance", "reason": "ok"},          # good
        {"turn_index": 3, "suggested_type": "price", "reason": "duplicate turn"},     # the same turn twice
        {"turn_index": 2, "suggested_type": "price", "reason": "a bot turn"},         # not a customer turn
        {"turn_index": 99, "suggested_type": "price", "reason": "out of range"},
        {"turn_index": "3", "suggested_type": "price", "reason": "index is a string"},
        {"turn_index": True, "suggested_type": "price", "reason": "bool index"},
        {"turn_index": 1, "suggested_type": "expensive", "reason": "unknown type"},
        {"turn_index": 1, "suggested_type": ["price"], "reason": "list type"},
        {"turn_index": 1, "suggested_type": "price"},                                  # no reason
        {"turn_index": 1, "suggested_type": "price", "reason": "   "},
        {"turn_index": 1, "suggested_type": "price", "reason": ["x"]},
        "not a dict", None, 7,
    ]}
    review = validate_review(data, TURNS, DETECTED)
    assert [i["turn_index"] for i in review["missed"]] == [3]
    assert review["missed"][0]["suggested_type"] in OBJECTION_TYPES


def test_types_come_only_from_the_nine_objection_types_and_topics_are_snake_case():
    assert OBJECTION_TYPES == sorted(["price", "monsoon", "maintenance", "roof_safety", "think_later", "ask_family",
                                      "competitor", "trust", "not_interested"])
    for t in OBJECTION_TYPES:
        review = validate_review({"missed": [{"turn_index": 1, "suggested_type": t, "reason": "r"}]}, TURNS, {})
        assert review["missed"][0]["suggested_type"] == t
    topics = {"Panel Cleaning": "panel_cleaning", "net-metering!": "net_metering", "  battery  ": "battery",
              "x": None, "": None, "पैनल": None, 5: None, "a" * 60: None, "9lives": None}
    for raw, expected in topics.items():
        review = validate_review({"unanswered_questions": [{"turn_index": 3, "topic": raw, "reason": "r"}]}, TURNS, {})
        got = review["unanswered_questions"][0]["topic"] if review["unanswered_questions"] else None
        assert got == expected, raw


def test_mislabeled_and_false_alarms_need_a_detected_label_that_differs():
    data = {"mislabeled": [{"turn_index": 1, "suggested_type": "price", "reason": "already right"},     # detected price
                           {"turn_index": 3, "suggested_type": "maintenance", "reason": "ok"},           # detected 'question'
                           {"turn_index": 4, "suggested_type": "price", "reason": "bot turn"}],
            "false_alarms": [{"turn_index": 5, "reason": "detected answer, nothing to flag"},
                             {"turn_index": 2, "reason": "a bot turn"}]}
    review = validate_review(data, TURNS, DETECTED)
    assert [i["turn_index"] for i in review["mislabeled"]] == [3] and review["mislabeled"][0]["detected"] == "question"
    assert [i["turn_index"] for i in review["false_alarms"]] == [5]  # something WAS detected (a plain answer)
    # a turn the system detected nothing for cannot be a false alarm or a mislabel
    none_detected = validate_review({"false_alarms": [{"turn_index": 1, "reason": "x"}],
                                     "mislabeled": [{"turn_index": 1, "suggested_type": "price", "reason": "x"}]}, TURNS, {})
    assert none_detected["false_alarms"] == [] and none_detected["mislabeled"] == []


def test_at_most_eight_items_per_list():
    turns = [{"speaker": "customer", "text": f"remark {i}", "line_id": None} for i in range(20)]
    data = {"missed": [{"turn_index": i, "suggested_type": "price", "reason": f"r{i}"} for i in range(20)],
            "unanswered_questions": [{"turn_index": i, "topic": "topic", "reason": "r"} for i in range(20)]}
    review = validate_review(data, turns, {})
    assert len(review["missed"]) == MAX_ITEMS == 8 and len(review["unanswered_questions"]) == 8
    assert [i["turn_index"] for i in review["missed"]] == list(range(8))  # the first eight, in order


def test_personal_data_is_scrubbed_from_reasons_and_text():
    data = {"missed": [{"turn_index": 5, "suggested_type": "trust",
                        "reason": "Pankaj gave 9876543210 and pankaj@example.com, lives at 12 MG Road 411001"}]}
    review = validate_review(data, TURNS, {}, scrub_terms=["Pankaj"])
    item = review["missed"][0]
    for leaked in ["Pankaj", "9876543210", "pankaj@example.com", "411001"]:
        assert leaked not in item["reason"] and leaked not in item["text"], leaked
    assert "[name]" in item["reason"] and "[number]" in item["reason"] and "[email]" in item["reason"]
    assert len(item["reason"]) <= 200
    long = validate_review({"missed": [{"turn_index": 1, "suggested_type": "price", "reason": "x" * 500}]}, TURNS, {})
    assert len(long["missed"][0]["reason"]) == 200


def test_the_prompt_is_clean_and_carries_the_transcript_and_the_detections():
    chat = fake_chat(GOOD)
    review_transcript(chat, TURNS, DETECTED)
    system, user = chat.messages[0]["content"], chat.messages[1]["content"]
    for t in OBJECTION_TYPES:
        assert t in system
    assert "exactly these four lists" in system and "At most 8 items per list" in system
    assert "NEVER put personal data in a reason" in system and "turn_index is the number in square brackets" in system
    assert "[1] customer: bill bahut mehenga aata hai\n    detected: objection:price" in user
    assert "[0] bot (ask_bill): आपका bill कितना आता है?" in user
    assert "[7] customer: ghar mein pooch ke batata hoon\n    detected: answer" in user
    assert "[4] bot (ask_roof_type)" in user and "detected: nothing" not in user.split("[4]")[1].split("[5]")[0]
    assert "{" not in user  # no dict dump for the model to echo


def test_turn_objects_and_detected_lists_work_as_well_as_dicts():
    turns = [SimpleNamespace(speaker="bot", text="q?", line_id="ask_bill"),
             SimpleNamespace(speaker="customer", text="mehenga hai", line_id=None)]
    review = review_transcript(
        fake_chat({"false_alarms": [{"turn_index": 1, "reason": "not about solar"}]}), turns, [(1, "objection:price")])
    assert review["false_alarms"][0]["detected"] == "objection:price"
    review = review_transcript(fake_chat({"false_alarms": [{"turn_index": 1, "reason": "x"}]}), turns,
                               [{"turn_index": 1, "label": "objection:trust"}])
    assert review["false_alarms"][0]["detected"] == "objection:trust"


def test_the_default_reviewer_is_sarvam_105b_at_low_temperature_with_a_big_token_budget(monkeypatch):
    import sarvamai

    from voice_agent.nlu.review import REVIEW_MAX_TOKENS, make_review_chat, model_name

    calls = []

    class FakeClient:
        def __init__(self, **kw):
            self.chat = SimpleNamespace(completions=lambda **kw: calls.append(kw) or SimpleNamespace(
                choices=[SimpleNamespace(finish_reason="stop", message=SimpleNamespace(content="{}"))], usage=None))

    monkeypatch.setattr(sarvamai, "SarvamAI", FakeClient)
    monkeypatch.delenv("REVIEW_MODEL", raising=False)
    chat = make_review_chat(SimpleNamespace(sarvam_api_key="x"))
    assert model_name(chat) == "sarvam-105b" and chat([{"role": "user", "content": "hi"}]) == "{}"
    assert calls[0]["model"] == "sarvam-105b" and calls[0]["temperature"] == 0.2
    assert calls[0]["max_tokens"] == REVIEW_MAX_TOKENS >= 2000 and calls[0]["response_format"] == {"type": "json_object"}

    monkeypatch.setenv("REVIEW_MODEL", "sarvam-105b-conversations")
    assert model_name(make_review_chat(SimpleNamespace(sarvam_api_key="x"))) == "sarvam-105b-conversations"
    assert model_name(make_review_chat(SimpleNamespace(sarvam_api_key="x"), model="explicit")) == "explicit"


def test_any_chat_callable_plugs_in_and_the_model_name_is_recorded():
    from voice_agent.nlu.review import model_name, run_review

    def other_provider(messages):
        return json.dumps(GOOD)

    assert model_name(other_provider) == "custom"
    other_provider.model_name = "gemini-flash"
    result = run_review(other_provider, TURNS, DETECTED)
    assert result["model"] == "gemini-flash" and count_suggestions(result["review"]) == 5
    assert set(result) == {"model", "review"} and list(result["review"]) == list(LISTS)
    assert run_review(fake_chat("junk"), TURNS, DETECTED) == {"model": "custom", "review": empty_review()}


def test_a_hung_reviewer_times_out_into_an_empty_result():
    import time

    def hang(messages):
        time.sleep(1.0)
        return json.dumps(GOOD)

    started = time.perf_counter()
    review = review_transcript(hang, TURNS, DETECTED, timeout_s=0.1)
    assert review == empty_review() and time.perf_counter() - started < 0.6
    from voice_agent.nlu.review import REVIEW_TIMEOUT_S

    assert REVIEW_TIMEOUT_S == 20.0


# ---- the transcript the reviewer reads must contain EVERY turn -----------------------------------------------

def real_shaped_turns():
    """The shape of a real record: acknowledgments and questions as consecutive bot turns, with line ids."""
    from voice_agent.flow.record import Turn

    spec = [
        ("bot", "नमस्ते Pankaj जी,", "greet_identity", None), ("bot", "मैं Pari SolarSquare से, दो मिनट बात हो पाएगी?", "intro", None),
        ("customer", "haan boliye", None, "answer"),
        ("bot", "और हाँ, quality के लिए call record हो रही है.", "recording_note", None),
        ("bot", "तो बताइए, solar के बारे में क्या सोच रहे थे?", "ask_open", None),
        ("customer", "ghar ke liye dekh raha tha", None, "answer"),
        ("bot", "अच्छा", "ack_6", None), ("bot", "आपका bill कितना आता है?", "ask_bill", None),
        ("customer", "teen hazaar", None, "answer"),
        ("bot", "बढ़िया", "ack_3", None), ("bot", "और meter किसके नाम पर है?", "ask_meter", None),
        ("customer", "mehenga lagta hai", None, "answer"),
    ]
    return [Turn(sp, text, float(i), line_id=lid) for i, (sp, text, lid, _intent) in enumerate(spec)]


def test_every_bot_and_customer_turn_is_in_the_prompt_with_its_text_and_line_id():
    turns = real_shaped_turns()
    chat = fake_chat({})
    review_transcript(chat, turns, {2: "answer", 5: "answer", 8: "answer", 11: "answer"})
    user = chat.messages[1]["content"]
    for i, turn in enumerate(turns):
        assert f"[{i}] " in user, i  # no gaps in the numbering
        assert turn.text in user, turn.text  # every bot question and acknowledgment, not just the customer's words
        if turn.line_id:
            assert f"({turn.line_id})" in user, turn.line_id
    # the ack and the question that follows it, side by side
    assert "[6] bot (ack_6): अच्छा\n[7] bot (ask_bill): आपका bill कितना आता है?" in user
    assert "[9] bot (ack_3): बढ़िया\n[10] bot (ask_meter): और meter किसके नाम पर है?" in user
    assert "(12 turns: 4 customer, 8 bot)" in user
    numbers = [int(line.split("]")[0][1:]) for line in user.splitlines() if line.startswith("[")]
    assert numbers == list(range(12))


def test_the_same_holds_for_dict_transcripts_and_turns_the_model_never_has_to_guess_at():
    turns = [{"speaker": t.speaker, "text": t.text, "line_id": t.line_id} for t in real_shaped_turns()]
    chat = fake_chat({})
    review_transcript(chat, turns, [])
    user = chat.messages[1]["content"]
    assert all(t["text"] in user for t in turns) and user.count("\n[") + 1 >= 12


def test_the_reviewer_is_told_to_check_every_customer_turn_even_when_nothing_was_detected_with_examples():
    chat = fake_chat({})
    review_transcript(chat, TURNS, DETECTED)
    system = " ".join(chat.messages[0]["content"].split())  # whitespace-normalised
    assert "Go through EVERY customer turn one by one" in system
    assert 'even when "detected" says nothing or "answer"' in system
    assert "Read the bot turn just before it" in system
    for t in OBJECTION_TYPES:
        assert t in system  # the nine types it checks each turn against
    assert 'Customer "ye to bahut mehenga hoga", detected "answer" -> MISSED, suggested_type "price"' in system
    assert 'Customer "bijli ka bill bahut aata hai", detected "objection:price" -> a false alarm' in system
    assert "unanswered_questions" in system.split("Examples")[1]  # an unanswered-question example too


# ---- non-objection categories ------------------------------------------------------------------------------------

def test_categories_are_valid_suggested_types_alongside_the_nine_objection_types():
    from voice_agent.nlu.review import CATEGORIES, SUGGESTION_TYPES

    assert CATEGORIES == ["annoyance", "feedback", "hurry", "hold", "callback", "dont_know", "dnc", "wrong_person", "repeat"]
    assert SUGGESTION_TYPES == OBJECTION_TYPES + CATEGORIES and len(OBJECTION_TYPES) == 9
    for category in CATEGORIES:
        review = validate_review({"missed": [{"turn_index": 5, "suggested_type": category, "reason": "r"}]}, TURNS, {})
        assert review["missed"][0]["suggested_type"] == category, category
    # a type that is in neither list is still dropped
    for bad in ["expensive", "annoyed", "think_later_or_complaint", ["complaint"], None, 3]:
        review = validate_review({"missed": [{"turn_index": 5, "suggested_type": bad, "reason": "r"}]}, TURNS, {})
        assert review["missed"] == [], bad


def test_a_complaint_the_system_took_for_think_later_is_a_valid_mislabel():
    data = {"mislabeled": [{"turn_index": 1, "suggested_type": "annoyance", "reason": "annoyed at the number of questions"}]}
    review = validate_review(data, TURNS, {1: "objection:think_later"})
    assert review["mislabeled"] == [{"turn_index": 1, "text": "bill bahut mehenga aata hai", "detected": "objection:think_later",
                                     "suggested_type": "annoyance", "reason": "annoyed at the number of questions"}]
    # already right: the controller records "complaint", the library calls it annoyance
    same = validate_review(data, TURNS, {1: "complaint"})
    assert same["mislabeled"] == []


def test_the_review_prompt_lists_every_category_and_says_annoyance_is_not_think_later():
    chat = fake_chat({})
    review_transcript(chat, TURNS, DETECTED)
    system = " ".join(chat.messages[0]["content"].split())
    for category in ["annoyance", "feedback", "hurry", "hold", "callback", "dont_know", "dnc", "wrong_person", "repeat"]:
        assert f"- {category}:" in system, category
    assert "NOT objections, which you may also give as suggested_type" in system
    assert "Annoyance at the bot or its questions is annoyance; it is NOT think_later and not an objection about solar" in system
    assert 'for example "आप बहुत सवाल पूछ रहे हैं"' in system
    for t in OBJECTION_TYPES:
        assert t in system  # the nine objection types are still listed


def test_old_category_names_are_accepted_as_aliases():
    for old, new in [("complaint", "annoyance"), ("repeat_request", "repeat"), ("wrong_number", "wrong_person"), ("busy", "callback")]:
        review = validate_review({"missed": [{"turn_index": 5, "suggested_type": old, "reason": "r"}]}, TURNS, {})
        assert review["missed"][0]["suggested_type"] == new, old
