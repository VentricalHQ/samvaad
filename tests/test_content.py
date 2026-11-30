import re
from pathlib import Path

import yaml

CONTENT = Path(__file__).resolve().parents[1] / "content" / "lead_qualification.yaml"

REQUIRED_LINES = """ask_bill ask_bill_over_1500 ask_meter
ask_roof_type ask_roof_pipe ask_roof_area ask_property ask_noc ask_name_match ask_discom ask_location
ask_timeline ask_finance ask_who_speaking ask_other_interest silence_callback_offer close_confirm_pref hold_ok hold_checkin hold_continue_offer ask_pending_prefix issue_ack issue_route greet_identity identity_again intro recording_note ask_open pitch_short ask_permission ask_roof_combo ask_roof_type_help close_offer close_offer_day ask_discom_city summary_before_slots ack_city ack_bill ask_callback_clarify callback_confirm ask_preferred_day offer_slots_day close_recap_day rebuttal_price rebuttal_monsoon rebuttal_maintenance rebuttal_roof_safety rebuttal_think_later rebuttal_ask_family rebuttal_competitor rebuttal_trust rebuttal_not_interested reassure_price reassure_monsoon reassure_maintenance reassure_roof_safety reassure_trust ask_house_name any_more_questions question_noted faq_again_prefix noisy_line_close apology_short confirm_bill_low confirm_no_meter confirm_meter_pending confirm_roof_brick confirm_roof_round_pipe confirm_area_small confirm_no_noc close_recap_1 close_recap_2 close_recap_3 any_questions goodbye nq_close routed_close
ask_callback_time callback_close wrong_number_close dnc_close reprompt silence_close handover""".split()
REQUIRED_FAQ = """visit_free visit_process subsidy_process emi_available monsoon maintenance roof_safety
why_solarsquare warranty_general installation_time are_you_ai""".split()
BANNED = ["₹", "%", "GST", "डिस्काउंट", "discount", "गारंटी", "guarantee", "78,000", "insurance", "बीमा"]
BANNED_PHRASES = ["confirm कर दिया", "confirmed", "कन्फर्म कर दिया", "Confirm हो गया"]


def load():
    return yaml.safe_load(CONTENT.read_text(encoding="utf-8"))


def all_texts(data):
    for entry in data["lines"] + data["faq"]:
        for mood, variants in entry["text"].items():
            for v in variants:
                yield entry["id"], mood, v


def test_all_required_ids_present():
    data = load()
    assert set(REQUIRED_LINES) <= {e["id"] for e in data["lines"]}
    assert set(REQUIRED_FAQ) <= {e["id"] for e in data["faq"]}


def test_no_banned_terms_in_content():
    raw = CONTENT.read_text(encoding="utf-8")
    for term in BANNED:
        assert term.lower() not in raw.lower(), term


def test_never_says_confirmed():
    for lid, _, text in all_texts(load()):
        for p in BANNED_PHRASES:
            assert p.lower() not in text.lower(), (lid, p)


def test_structure_and_ask_lines_end_with_one_question():
    data = load()
    for entry in data["lines"] + data["faq"]:
        assert entry["tone"] in {"warm", "enthusiastic", "empathetic", "calm", "brisk"}, entry["id"]
        assert entry["text"].get("normal"), entry["id"]
        for mood, variants in entry["text"].items():
            assert mood in {"normal", "empathetic", "brisk", "continue"} and 1 <= len(variants) <= 3
    for lid, mood, text in all_texts(data):
        if (lid.startswith(("ask_", "confirm_")) and lid != "ask_pending_prefix") or lid in {"offer_slots_day", "any_questions",
                                                    "any_more_questions", "noisy_line_close"}:
            assert text.count("?") == 1 and text.rstrip().endswith("?"), (lid, mood)


def test_are_you_ai_says_plainly_yes_and_never_denies():
    faq = {e["id"]: e for e in load()["faq"]}
    variants = faq["are_you_ai"]["text"]["normal"]
    assert len(variants) >= 2
    for v in variants:
        assert "AI" in v and "SolarSquare" in v
        for denial in ["नहीं", "not ", "इंसान", "human", "असली", "real person"]:
            assert denial.lower() not in v.lower(), (v, denial)
    # the interpreter finds it through this description
    assert "AI" in faq["are_you_ai"]["describe"] and "robot" in faq["are_you_ai"]["describe"]


def test_no_line_claims_or_implies_being_human_and_only_are_you_ai_mentions_ai():
    human_claims = ["इंसान", "human", "असली", "real person", "insaan", "मैं भी सोच", "मेरा घर", "मेरे परिवार",
                    "मैं खुद आऊँगी", "मैं आऊँगी"]
    for lid, _, text in all_texts(load()):
        for claim in human_claims:
            assert claim.lower() not in text.lower(), (lid, claim)
        if lid != "are_you_ai":
            assert not re.search(r"\b(AI|robot|bot|virtual|machine)\b", text, re.I), lid
            assert "रोबोट" not in text, lid


def test_ask_lines_have_variants_so_repeats_differ():
    data = load()
    for entry in data["lines"]:
        if (entry["id"].startswith(("ask_", "confirm_")) and entry["id"] != "ask_pending_prefix") or entry["id"] in {"offer_slots_day", "any_questions", "any_more_questions",
                                                              "callback_confirm", "hold_continue_offer", "greet_identity", "identity_again",
                                                              "intro", "close_offer", "close_offer_day"}:
            assert 2 <= len(entry["text"]["normal"]) <= 3, entry["id"]


def test_pools_for_acks_fillers_and_backchannels():
    ids = {e["id"]: e for e in load()["lines"]}
    pools = {"ack_short_": 3, "filler_": 4, "bc_": 4}
    for prefix, minimum in pools.items():
        found = [i for i in ids if i.startswith(prefix)]
        assert len(found) >= minimum, prefix
        for i in found:
            text = ids[i]["text"]["normal"][0]
            assert len(ids[i]["text"]["normal"]) == 1 and len(text) <= 14 and "{" not in text, i
    acks = [i for i in ids if i.startswith("ack_") and not i.startswith("ack_short_") and "{" not in ids[i]["text"]["normal"][0]]
    assert len(acks) >= 6
    for i in acks:
        assert len(ids[i]["text"]["normal"][0]) <= 14 and "{" not in ids[i]["text"]["normal"][0]


def test_slot_recaps_are_static_and_say_noted_not_confirmed():
    lines = {e["id"]: e for e in load()["lines"]}
    for n, words in {1: "सुबह", 2: "दोपहर", 3: "शाम"}.items():
        for variants in lines[f"close_recap_{n}"]["text"].values():
            for v in variants:
                assert "{" not in v and words in v and "note कर लिया" in v and "confirm करेगी" in v


def test_confirmation_lines_are_static_questions_that_state_the_disqualifying_fact():
    lines = {e["id"]: e for e in load()["lines"]}
    expect = {"confirm_bill_low": "डेढ़ हज़ार", "confirm_no_meter": "meter", "confirm_meter_pending": "permanent", "confirm_roof_brick": "ईंट",
              "confirm_roof_round_pipe": "गोल", "confirm_area_small": "अट्ठाईस गज", "confirm_no_noc": "NOC"}
    for lid, word in expect.items():
        assert set(lines[lid]["text"]) == {"normal"} and len(lines[lid]["text"]["normal"]) == 2, lid
        for v in lines[lid]["text"]["normal"]:
            assert word in v and "{" not in v and v.count("?") == 1 and v.endswith("?"), (lid, v)


def _words(text):
    return len(text.split())


def test_new_conversation_lines_are_static_with_two_variants():
    lines = {e["id"]: e for e in load()["lines"]}
    for lid in ["any_more_questions", "question_noted", "ask_house_name", "faq_again_prefix", "noisy_line_close"]:
        assert set(lines[lid]["text"]) - {"continue"} == {"normal"} and len(lines[lid]["text"]["normal"]) == 2, lid
        for v in lines[lid]["text"]["normal"]:
            assert "{" not in v, (lid, v)
    for v in lines["faq_again_prefix"]["text"]["normal"]:
        assert len(v.split()) <= 5 and not v.endswith("?")  # a prefix spoken before an FAQ answer
    for v in lines["question_noted"]["text"]["normal"]:
        assert "note कर लिया" in v and "visit" in v and "?" not in v  # a statement, no promise of an answer now
    for v in lines["noisy_line_close"]["text"]["normal"]:
        assert "call" in v and v.count("?") == 1 and v.endswith("?")
    for v in lines["ask_house_name"]["text"]["normal"]:
        assert "घर" in v and "नाम" in v and v.count("?") == 1


def test_any_questions_works_after_booking_and_before_a_callback_close():
    """It must not assume a visit was booked or a topic was discussed."""
    variants = next(e for e in load()["lines"] if e["id"] == "any_questions")["text"]["normal"]
    assert any("जाने से पहले" in v for v in variants)
    for v in variants:
        for assumes in ["slot", "visit", "और कुछ", "कुछ और", "booking"]:
            assert assumes not in v, (v, assumes)
        assert v.count("?") == 1 and v.endswith("?")


OBJECTION_TYPES = ["price", "monsoon", "maintenance", "roof_safety", "think_later", "ask_family", "competitor",
                   "trust", "not_interested"]
# nothing that sounds like a saving, an offer, a guarantee or pressure: Ashwin has not approved figures
REBUTTAL_BANNED = ["limited", "सीमित", "जल्दी करें", "आज ही", "last chance", "offer", "सस्ता", "cheap", "बचत", "बचा",
                   "saving", "free बिजली", "मुफ़्त बिजली", "पक्का", "100", "हमेशा", "कभी नहीं"]


def _rebuttal_entries():
    lines = {e["id"]: e for e in load()["lines"]}
    return ([lines[f"rebuttal_{t}"] for t in OBJECTION_TYPES]
            + [lines[f"reassure_{t}"] for t in ["price", "monsoon", "maintenance", "roof_safety", "trust"]])


def test_rebuttals_have_two_or_three_short_variants_and_reassurances_are_shorter():
    lines = {e["id"]: e for e in load()["lines"]}
    for t in OBJECTION_TYPES:
        variants = lines[f"rebuttal_{t}"]["text"]["normal"]
        assert 2 <= len(variants) <= 3, t
        for v in variants:
            sentences = [x for x in re.split(r"[.?!।]", v) if x.strip()]
            assert len(sentences) <= 2, (t, v)
    for t in ["price", "monsoon", "maintenance", "roof_safety", "trust"]:
        longest_reassure = max(len(v) for v in lines[f"reassure_{t}"]["text"]["normal"])
        shortest_rebuttal = min(len(v) for v in lines[f"rebuttal_{t}"]["text"]["normal"])
        assert longest_reassure < shortest_rebuttal, t


def test_rebuttals_have_no_figures_and_no_offers_urgency_or_promises():
    for entry in _rebuttal_entries():
        for mood, variants in entry["text"].items():
            for v in variants:
                assert not re.search(r"[0-9०-९]", v), (entry["id"], v)  # no digits at all
                assert "?" not in v, (entry["id"], v)  # no hard push: they end with a statement
                assert "{" not in v, (entry["id"], v)  # static, so they can be pre-generated
                for banned in REBUTTAL_BANNED:
                    assert banned.lower() not in v.lower(), (entry["id"], banned)


def test_rebuttal_claims_stay_inside_the_approved_facts():
    """Spot checks: each topic only says things the KB safe answers allow."""
    lines = {e["id"]: " ".join(e["text"]["normal"]) for e in load()["lines"]}
    assert "EMI" in lines["rebuttal_price"] and "free" in lines["rebuttal_price"]
    assert "grid backup" in lines["rebuttal_monsoon"] and "थोड़ी कम" in lines["rebuttal_monsoon"]
    assert "सफ़ाई" in lines["rebuttal_maintenance"] and "health check" in lines["rebuttal_maintenance"]
    assert "structural assessment" in lines["rebuttal_roof_safety"] and "IIT Bombay" in lines["rebuttal_roof_safety"]
    assert "commitment" in lines["rebuttal_think_later"]
    assert "free design" in lines["rebuttal_competitor"]
    assert "संतुष्ट" in lines["rebuttal_trust"] and "subsidy paperwork" in lines["rebuttal_trust"]


def test_day_flow_lines():
    lines = {e["id"]: e for e in load()["lines"]}
    assert all("{" not in v for v in lines["ask_preferred_day"]["text"]["normal"])
    for variants in lines["offer_slots_day"]["text"].values():
        for v in variants:
            assert "{day}" in v and all(w in v for w in ["सुबह", "दोपहर", "शाम"]) and v.count("?") == 1, v
    for variants in lines["close_recap_day"]["text"].values():
        for v in variants:
            assert "{day}" in v and "{slot}" in v and "note कर लिया" in v and "confirm करेगी" in v, v


def test_unused_lines_were_removed():
    ids = {e["id"] for e in load()["lines"]}
    assert "retention" not in ids and "faq_defer" not in ids  # replaced by the rebuttals and question_noted
    # the free-flow controller no longer uses these
    for gone in ["greet", "opening", "ask_interest", "pitch", "ask_visit_ok", "offer_slots", "steer_visit"]:
        assert gone not in ids, gone
    for kept in ["ask_discom", "ask_discom_city", "ask_timeline", "ask_finance", "ask_name_match", "ask_house_name",
                 "offer_slots_day"]:
        assert kept in ids, kept  # the controller still references these


def test_script_rewrite_reasons_live_lines_and_connectives():
    lines = {e["id"]: e for e in load()["lines"]}
    # reasons on at least four asks ("ताकि ..."), in one variant each
    with_reason = [i for i in ["ask_bill", "ask_meter", "ask_roof_area", "ask_location"]
                   if any("ताकि" in v for v in lines[i]["text"]["normal"])]
    assert with_reason == ["ask_bill", "ask_meter", "ask_roof_area", "ask_location"]
    # more "और ..." / "अच्छा, तो ..." variants, which need no ack before them
    starters = [v for e in lines.values() if e["id"].startswith("ask_") for v in e["text"]["normal"]
                if v.startswith(("और ", "अच्छा, तो "))]
    assert len(starters) >= 8
    # static ask_discom has no state-specific example; the city-aware one takes {example}
    assert all("MSEDCL" not in v and "{" not in v for v in lines["ask_discom"]["text"]["normal"])
    for variants in lines["ask_discom_city"]["text"].values():
        assert all("{example}" in v and v.count("?") == 1 and v.endswith("?") for v in variants)
    assert len(lines["ask_discom_city"]["text"]["normal"]) >= 2
    for lid, placeholder in [("ack_city", "{city}"), ("ack_bill", "{amount}"), ("summary_before_slots", "{summary}"),
                             ("callback_confirm", "{when}")]:
        for variants in lines[lid]["text"].values():
            assert all(placeholder in v for v in variants), lid
        assert len(lines[lid]["text"]["normal"]) >= 2, lid
    for lid in ["ack_city", "ack_bill"]:
        assert all("?" not in v for v in lines[lid]["text"]["normal"])


def test_summary_before_slots_does_not_judge_the_roof_or_promise_anything():
    summary = next(e for e in load()["lines"] if e["id"] == "summary_before_slots")
    for variants in summary["text"].values():
        for v in variants:
            for judgement in ["अच्छी लग", "suitable", "उपयुक्त", "सही है", "perfect", "बढ़िया है", "पक्का"]:
                assert judgement not in v, (v, judgement)  # a roof is never called suitable before an assessment
            assert "?" not in v and "{summary}" in v


def test_callback_validation_lines():
    lines = {e["id"]: e for e in load()["lines"]}
    clarify = lines["ask_callback_clarify"]["text"]["normal"]
    assert len(clarify) == 2 and all("{" not in v and v.endswith("?") for v in clarify)
    assert any("जैसे कल शाम" in v for v in clarify)
    confirm = lines["callback_confirm"]["text"]["normal"]
    assert all("{when}" in v and "call" in v and v.endswith("?") for v in confirm)


SPOKEN_ACRONYMS = ["RCC", "DISCOM"]  # EMI and NOC stay: callers really say them
DOUBLED = ["चौकोर square", "गोल round", "square चौकोर", "round गोल", "सरकारी government", "government सरकारी"]


def test_no_spoken_acronyms_or_doubled_words_in_any_line():
    for lid, mood, text in all_texts(load()):
        for acronym in SPOKEN_ACRONYMS:
            assert acronym not in text, (lid, acronym)  # the voice spells RCC letter by letter
        for pair in DOUBLED:
            assert pair not in text, (lid, pair)  # a Hindi word followed by its English twin
        words = [w.strip(".,?!।:;\"'").lower() for w in text.split()]
        assert all(a != b for a, b in zip(words, words[1:])), (lid, text)  # the same word twice in a row


def test_roof_questions_read_naturally():
    lines = {e["id"]: e for e in load()["lines"]}
    roof_type = lines["ask_roof_type"]["text"]
    assert roof_type["normal"][0].startswith("Panels छत पर लगेंगे")  # context before the question
    assert all("roof की बात" not in v for vs in roof_type.values() for v in vs)
    assert roof_type["brisk"] == ["छत पक्की है या टीन की?"]
    assert any("सीमेंट" in v for v in roof_type["empathetic"])
    pipes = [v for vs in lines["ask_roof_pipe"]["text"].values() for v in vs]
    assert all("square" not in v and "round" not in v for v in pipes)
    assert lines["confirm_roof_round_pipe"]["text"]["normal"][0] == "मतलब pipe गोल वाले हैं, चौकोर नहीं, सही?"
    assert "बीस बाय तीस" in " ".join(lines["ask_roof_area"]["text"]["normal"])
    assert "ईंट" in " ".join(lines["confirm_roof_brick"]["text"]["normal"])


def test_every_ask_line_has_a_continue_variant_that_needs_no_ack_before_it():
    """When no ack plays, the controller asks in mood "continue": it must open with a connective itself."""
    wanted = [e for e in load()["lines"] if (e["id"].startswith("ask_") and e["id"] != "ask_pending_prefix")
              or e["id"] in {"offer_slots_day"}]
    assert len(wanted) >= 20
    for entry in wanted:
        variants = entry["text"].get("continue")
        assert variants and 1 <= len(variants) <= 3, entry["id"]
        for v in variants:
            assert v.startswith(("और ", "अच्छा, तो ")), (entry["id"], v)
            assert v.count("?") == 1 and v.endswith("?"), (entry["id"], v)
            assert not re.search(r"[0-9०-९]", v) and "RCC" not in v, (entry["id"], v)
        # and the placeholders match the normal variants of the same line
        needs = {ph for t in entry["text"]["normal"] for ph in re.findall(r"\{(\w+)\}", t)}
        for v in variants:
            assert set(re.findall(r"\{(\w+)\}", v)) <= needs, (entry["id"], v)


def test_apology_short_is_a_soft_static_line_with_three_variants():
    line = next(e for e in load()["lines"] if e["id"] == "apology_short")
    variants = line["text"]["normal"]
    assert len(variants) == 3 and variants[0] == "माफ़ कीजिए जी, बस दो-तीन बातें और, फिर हो गया."
    for v in variants:
        assert "{" not in v and "?" not in v and len(v.split()) <= 10, v
        assert not re.search(r"\b(AI|robot|bot)\b", v)


def test_free_flow_lines():
    lines = {e["id"]: e for e in load()["lines"]}

    def normal(lid):
        return lines[lid]["text"]["normal"]

    # identity: live, with the name, one question each
    for lid in ["greet_identity", "identity_again"]:
        assert all("{name}" in v and v.count("?") == 1 and v.endswith("?") for v in normal(lid)), lid
    assert normal("greet_identity")[0] == "हेलो, नमस्ते! क्या मेरी बात {name} जी से हो रही है?"
    assert normal("identity_again")[0] == "{name} जी से बात हो सकती है?"
    # intro: static, ends with the consent question, never mentions the recording or AI
    for variants in lines["intro"]["text"].values():
        for v in variants:
            assert "{agent}" in v and "SolarSquare" in v and v.rstrip().endswith("?"), v
            assert "record" not in v.lower() and "रिकॉर्ड" not in v and not re.search(r"\bAI\b", v), v
    for variants in lines["intro"]["text"].values():
        assert all("enquiry" in v or "पूछा था" in v for v in variants)  # the hook: why we are calling
    assert max(len(v.split()) for vs in lines["intro"]["text"].values() for v in vs) <= 30  # about 12 s at most
    # recording notice: short, locked wording, a statement
    for v in normal("recording_note"):
        assert "record" in v and "quality" in v and "?" not in v and len(v.split()) <= 12, v
    assert normal("recording_note")[0] == "और हाँ, quality के लिए call record हो रही है."
    # Track A's briefed wording is the first variant of each
    assert normal("ask_open")[0] == "तो बताइए। आप घर के लिए solar के बारे में क्या सोच रहे थे?"
    assert normal("ask_permission")[0] == "आपके घर के हिसाब से सही design बने, इसके लिए कुछ बातें पूछनी हैं। चार-पाँच छोटी बातें पूछ लूँ?"
    assert normal("ask_roof_combo")[0] == "छत पक्की है या टीन की, और लगभग कितनी बड़ी होगी?"
    assert normal("close_offer")[0] == "तो मैं एक free visit रख देती हूँ। कल सुबह, दोपहर या शाम, कौन सा time ठीक रहेगा?"
    assert normal("intro")[0].startswith("जी, मैं {agent} बोल रही हूँ SolarSquare से। आपने solar के लिए enquiry की थी ना")
    # pitch_short: Ashwin's framing ("आपकी जानकारी के लिए बता दूँ"), two free visits, what each is for
    pitch = lines["pitch_short"]["text"]
    assert normal("pitch_short")[0] == ("आपकी जानकारी के लिए बता दूँ, हम installation से पहले दो फ्री विज़िट करते हैं। "
                                        "पहली में हमारी टीम छत देखकर डिज़ाइन बनाती है, और दूसरी में एक्सपर्ट आपको पूरी जानकारी देते हैं।")
    assert len(normal("pitch_short")[0].split()) <= 34  # the briefed sentence itself; the other variants are shorter
    for mood, variants in pitch.items():
        for v in variants:
            assert ("फ्री" in v or "free" in v) and "दो" in v and "?" not in v and "।" in v, v
            assert not re.search(r"[0-9०-९]", v), v
            assert "पहली" in v and "दूसरी" in v, v  # it says what each visit is for
            if v != normal("pitch_short")[0]:
                assert len(v.split()) <= 25, v
    # roof combo asks type and area in ONE question
    for v in normal("ask_roof_combo"):
        assert v.count("?") == 1 and ("पक्की" in v or "किस तरह" in v) and ("गज" in v or "बड़ी" in v or "size" in v), v
    # the roof help is a rephrase for someone who does not know the roof type
    help_lines = normal("ask_roof_type_help")
    assert len(help_lines) == 2 and "सीमेंट" in help_lines[0] and "टीन" in help_lines[0]
    assert help_lines[0].startswith("कोई बात नहीं जी। बस ये बता दीजिए")
    # assumptive close: a visit is set up and the slot is the only choice
    for lid in ["close_offer", "close_offer_day"]:
        for variants in lines[lid]["text"].values():
            for v in variants:
                assert "visit" in v and all(w in v for w in ["सुबह", "दोपहर", "शाम"]) and v.count("?") == 1, (lid, v)
    assert all("{day}" in v for vs in lines["close_offer_day"]["text"].values() for v in vs)
    assert all("{" not in v for v in normal("close_offer"))
    assert any("साढ़े नौ" in v and "साढ़े बारह" in v and "चार" in v for v in normal("close_offer"))  # exact times in one variant


def test_the_machine_sounding_filler_is_gone():
    texts = " ".join(t for _, _, t in all_texts(load()))
    assert "एक second" not in texts and "second…" not in texts
    ids = [e["id"] for e in load()["lines"] if e["id"].startswith("filler_")]
    assert ids == ["filler_1", "filler_2", "filler_4", "filler_5"]


def test_hold_and_issue_lines():
    lines = {e["id"]: e for e in load()["lines"]}

    def normal(lid):
        return lines[lid]["text"]["normal"]

    assert normal("hold_ok")[0] == "जी ज़रूर, आराम से देख लीजिए, मैं line पर हूँ." and len(normal("hold_ok")) == 3
    assert normal("hold_checkin")[0] == "जी, कोई जल्दी नहीं."
    for lid in ["hold_ok", "hold_checkin"]:
        assert all("?" not in v and "{" not in v and len(v.split()) <= 10 for v in normal(lid)), lid  # short, no pressure
    for v in normal("hold_continue_offer"):
        assert v.count("?") == 1 and v.endswith("?") and "{" not in v
    for v in normal("ask_pending_prefix"):
        assert "{item}" in v and v.endswith(",") and len(v.split()) <= 6, v  # a prefix, spoken before the question
    for lid in ["issue_ack", "issue_route"]:
        assert len(normal(lid)) == 2 and all("{" not in v and "?" not in v for v in normal(lid)), lid
    assert all("note कर लेती" in v for v in normal("issue_ack"))
    for v in normal("issue_route"):
        assert "support team" in v and not re.search(r"[0-9०-९]", v) and "घंटे" not in v  # no promised time
        assert "ठीक कर" not in v and "solve" not in v  # no promise that it will be fixed


def test_silence_callback_offer_and_close_confirm_pref():
    lines = {e["id"]: e for e in load()["lines"]}
    offer = lines["silence_callback_offer"]["text"]["normal"]
    assert len(offer) == 2 and offer[0] == "लगता है आवाज़ नहीं आ रही। क्या मैं थोड़ी देर में call करूँ?"
    assert all(v.count("?") == 1 and v.endswith("?") and "{" not in v and "call" in v for v in offer)
    confirm = lines["close_confirm_pref"]["text"]["normal"]
    assert len(confirm) == 2 and confirm[0] == "तो कल {slot} रख देती हूँ, ठीक है?"
    assert all("{slot}" in v and v.count("?") == 1 and v.endswith("?") for v in confirm)
    # it asks to confirm a preference: it never says the visit is confirmed
    assert all("confirm" not in v.lower() and "कन्फर्म" not in v for v in confirm)


# ---- pauses: a question that follows a statement is its own sentence ------------------------------------------

HAS_A_BREAK = ["intro", "ask_open", "ask_permission", "close_offer", "close_offer_day", "confirm_meter_pending", "confirm_no_noc",
               "confirm_bill_low", "hold_continue_offer", "silence_callback_offer", "noisy_line_close", "ask_roof_type_help",
               "ask_roof_type", "ask_meter", "ask_location", "ask_bill", "ask_bill_over_1500", "ask_timeline", "ask_noc",
               "ask_roof_combo", "ask_roof_area"]


def _break_before_the_question(text):
    """True if a sentence ends (। or .) somewhere before the final sentence."""
    return bool(re.search(r"[.।]\s", text[:-1])) or bool(re.search(r"[.।]$", text[:-1].rstrip()))


def test_two_part_lines_break_into_sentences_so_the_voice_pauses():
    lines = {e["id"]: e for e in load()["lines"]}
    # every audited line has at least one variant where the question is its own sentence
    for lid in HAS_A_BREAK:
        variants = [v for vs in lines[lid]["text"].values() for v in vs]
        assert any(_break_before_the_question(v) for v in variants), lid
    # Ashwin's example: the intro's consent question starts a sentence of its own
    assert "दो मिनट बात करनी थी। क्या अभी बात हो सकती है?" in lines["intro"]["text"]["normal"][0]
    # and no long question is left running on in one breath
    for e in lines.values():
        for mood, variants in e["text"].items():
            for v in variants:
                if v.rstrip().endswith("?") and len(v.split()) >= 20:
                    assert _break_before_the_question(v), (e["id"], mood, v)


def test_sentence_ends_use_the_danda_or_a_full_stop_never_a_comma_before_a_question_in_the_briefed_lines():
    lines = {e["id"]: e for e in load()["lines"]}
    for lid in ["close_offer", "close_offer_day"]:
        for variants in lines[lid]["text"].values():
            for v in variants:
                assert re.search(r"[।.] .*\?$", v), (lid, v)  # "...रख देती हूँ। कल सुबह, दोपहर या शाम, कौन सा time ठीक रहेगा?"


# ---- acknowledgments ----------------------------------------------------------------------------------------

def test_the_ack_pool_is_varied_and_has_no_kuch_baat_nahi():
    ids = {e["id"]: e["text"]["normal"][0] for e in load()["lines"]
           if e["id"].startswith("ack_") and not e["id"].startswith(("ack_short_", "ack_city", "ack_bill"))}
    texts = list(ids.values())
    assert len(set(texts)) == len(texts) >= 8  # no duplicates
    for wanted in ["हाँ जी", "जी, ठीक है", "समझ गई", "बिल्कुल"]:
        assert wanted in texts, wanted
    for text in list(texts) + [e["text"]["normal"][0] for e in load()["lines"] if e["id"].startswith("ack_short_")]:
        assert "कोई बात नहीं" not in text
    # "कोई बात नहीं" is not the opener of the ordinary questions either
    for e in load()["lines"]:
        if e["id"].startswith("ask_") and e["id"] not in ("ask_roof_type_help", "ask_who_speaking"):
            for variants in e["text"].values():
                assert not any(v.startswith("कोई बात नहीं") for v in variants), e["id"]


# ---- feedback about how the bot speaks, and someone else picking up ------------------------------------------

def test_feedback_ack_and_identity_other_ok():
    lines = {e["id"]: e for e in load()["lines"]}
    ack = lines["feedback_ack"]["text"]["normal"]
    assert len(ack) == 2 and ack[0] == "जी, ध्यान रखूँगी, धन्यवाद।" and all("?" not in v and "{" not in v for v in ack)
    other = lines["identity_other_ok"]["text"]["normal"]
    assert len(other) == 2 and other[0] == "जी, कोई बात नहीं। घर के लिए solar के बारे में बात करनी थी, दो मिनट हो पाएगा?"
    assert all(v.count("?") == 1 and v.endswith("?") and "{" not in v for v in other)
    assert all(not re.search(r"\b(AI|robot)\b", v) for v in ack + other)


# ---- pronunciation: "bill" is written बिल (Ashwin listened); "solar" stays in Latin letters ---------------------

def test_bill_is_written_in_devanagari_in_every_spoken_line_and_solar_stays_latin():
    for lid, mood, text in all_texts(load()):
        assert not re.search(r"(?i)\bbills?\b", text), (lid, mood, text)  # no Latin "bill" in anything spoken
    texts = " ".join(t for _, _, t in all_texts(load()))
    assert "बिल" in texts and "solar" in texts and "सोलर" not in texts  # Ashwin: solar sounds right in Latin letters
    lines = {e["id"]: e for e in load()["lines"]}
    assert lines["ask_bill"]["text"]["normal"][0] == "और आपका average monthly बिजली का बिल roughly कितना आ जाता है?"
    assert "बिल" in " ".join(lines["confirm_bill_low"]["text"]["normal"])
    assert "बिल" in " ".join(lines["ask_bill_over_1500"]["text"]["normal"])
    # ids keep their names: the controller calls ask_bill, ack_bill and confirm_bill_low
    assert {"ask_bill", "ack_bill", "confirm_bill_low", "ask_bill_over_1500"} <= set(lines)


def test_wrong_person_lines():
    lines = {e["id"]: e for e in load()["lines"]}
    who = lines["ask_who_speaking"]["text"]["normal"]
    assert who[0] == "कोई बात नहीं जी, आप कौन बोल रहे हैं?" and len(who) == 2
    assert all(v.count("?") == 1 and v.endswith("?") and "{" not in v for v in who)
    other = lines["ask_other_interest"]["text"]
    assert other["normal"][0] == "{contact_name} जी, क्या आप घर के लिए solar के बारे में सोच रहे हैं?"
    for variants in other.values():
        assert all("{contact_name}" in v and v.count("?") == 1 and "{" not in v.replace("{contact_name}", "") for v in variants)
    # both have a continue variant like every ask line
    assert "continue" in lines["ask_who_speaking"]["text"] and "continue" in other
