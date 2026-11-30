import re
from pathlib import Path

import yaml

from voice_agent.nlu.responder import has_roman_hindi
from voice_agent.objections import claims_check

BANK = Path(__file__).resolve().parents[1] / "content" / "questions.yaml"
BANNED = ["₹", "%", "रुपये", "रुपए", "guarantee", "गारंटी", "discount", "डिस्काउंट", "छूट", "offer", "GST", "insurance", "बीमा",
          "confirmed", "limited", "सीमित", "बचत", "saving", "सस्ता", "cheap", "zero bill", "free बिजली", "payback"]
REQUIRED_TOPICS = ["how_solar_works", "net_metering", "battery_needed", "power_cut", "panel_life", "dust_cleaning",
                   "app_monitoring", "experience_centre", "install_time", "visit_what", "documents_needed", "subsidy_steps",
                   "loan_process", "company_background", "warranty_general"]
MUST_DEFER = ["price_total", "savings_amount", "zero_bill", "payback", "emi_amount", "subsidy_amount", "discount_offer",
              "gst_question", "generation_guarantee", "loan_approval", "power_cut", "system_size", "warranty_general"]


def bank():
    return yaml.safe_load(BANK.read_text(encoding="utf-8"))


def sentences(text):
    return [s for s in re.split(r"(?<=[.?!।])\s+", text.strip()) if s.strip()]


def test_the_bank_has_about_fifty_entries_with_unique_ids_and_the_required_topics():
    entries = bank()
    ids = [e["id"] for e in entries]
    assert len(entries) >= 50 and len(set(ids)) == len(ids)
    for topic in REQUIRED_TOPICS:
        assert topic in ids, topic
    assert {"id", "topic", "defer", "questions", "answer", "script"} == set(entries[0])
    for e in entries:
        assert set(e) == {"id", "topic", "defer", "questions", "answer", "script"}, e["id"]  # script: the major version of the script the answer belongs to
        assert isinstance(e["defer"], bool)


def test_every_entry_has_three_to_five_distinct_phrasings_and_no_question_is_reused():
    seen = {}
    for e in bank():
        qs = e["questions"]
        assert 3 <= len(qs) <= 5, e["id"]
        assert len({q.lower() for q in qs}) == len(qs), e["id"]
        for q in qs:
            assert q.strip() and "{" not in q
            key = re.sub(r"[\s?।.,!]+", " ", q.lower()).strip()
            assert key not in seen, (e["id"], "duplicates", seen.get(key), q)
            seen[key] = e["id"]


def test_answers_are_short_figure_free_and_claims_safe():
    for e in bank():
        a = e["answer"]
        assert len(sentences(a)) <= 2, (e["id"], a)
        assert len(a.split()) <= 40, (e["id"], len(a.split()))
        assert not re.search(r"[0-9०-९]", a), (e["id"], a)  # no figures at all
        for word in BANNED:
            assert word.lower() not in a.lower(), (e["id"], word)
        assert claims_check(a) is None, (e["id"], claims_check(a))  # Track A's own spoken-text check
        assert not has_roman_hindi(a), (e["id"], a)  # Hindi in Devanagari, English in Latin
        assert not re.search(r"\b(AI|robot|bot)\b|इंसान|human", a), e["id"]
        assert "{" not in a and "?" not in a, e["id"]  # a statement, no placeholders


def test_questions_that_need_a_human_are_marked_defer_and_only_defer():
    entries = {e["id"]: e for e in bank()}
    for key in MUST_DEFER:
        assert entries[key]["defer"] is True, key
    for e in entries.values():
        if e["defer"]:
            assert re.search(r"expert|team", e["answer"]), e["id"]  # it points to who will answer
            assert len(e["answer"].split()) <= 30, e["id"]
        else:
            assert "expert visit पर साफ़" not in e["answer"] or "visit" in e["answer"], e["id"]
    assert 8 <= sum(e["defer"] for e in entries.values()) <= 25  # a mix: most questions get a real answer


def test_answers_stick_to_the_approved_facts_spot_checks():
    entries = {e["id"]: e["answer"] for e in bank()}
    assert "inverter" in entries["how_solar_works"] and "grid" in entries["net_metering"]
    assert "सफ़ाई" in entries["dust_cleaning"] and "health check" in entries["dust_cleaning"]
    assert "structural assessment" in entries["roof_safety"] and "IIT Bombay" in entries["wind_safety"]
    assert "grid backup" in entries["cloudy_weather"] and "थोड़ी कम" in entries["cloudy_weather"]
    assert "free" in entries["visit_free"] and "commitment" in entries["visit_free"]
    assert "design approve होने के बाद" in entries["install_time"] and "निर्भर" in entries["install_time"]
    assert "eligibility" in entries["subsidy_steps"] and "portal" in entries["subsidy_steps"]
    assert "EMI" in entries["loan_process"] and "eligibility" in entries["loan_process"]
    assert "संतुष्ट" in entries["customers_trust"] and "free design" in entries["local_vendor_compare"]
    assert "note" not in entries["call_recorded"] and "record" in entries["call_recorded"]


def test_answers_write_bill_in_devanagari_but_customer_phrasings_keep_whatever_they_say():
    entries = {e["id"]: e for e in bank()}
    for e in entries.values():
        assert not re.search(r"(?i)\bbills?\b", e["answer"]), e["id"]  # spoken text: बिल
    assert "बिल" in entries["documents_needed"]["answer"] and "बिल" in entries["visit_prep"]["answer"]
    # what customers (and the STT) say stays as it is, so matching still works
    assert any("bill" in q.lower() for q in entries["visit_prep"]["questions"])
