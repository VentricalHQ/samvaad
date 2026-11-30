import re
from pathlib import Path

import yaml

from voice_agent.lines import content_file

CONTENT = Path(__file__).resolve().parents[1] / "content"


def facts():
    return yaml.safe_load((CONTENT / "fact_sheet.yaml").read_text(encoding="utf-8"))


def persona():
    return yaml.safe_load((CONTENT / "personas" / "pari.yaml").read_text(encoding="utf-8"))


def test_content_file_follows_content_dir(tmp_path, monkeypatch):
    monkeypatch.setenv("CONTENT_DIR", str(tmp_path))
    assert content_file("fact_sheet.yaml") == tmp_path / "fact_sheet.yaml"
    monkeypatch.delenv("CONTENT_DIR")
    assert content_file("fact_sheet.yaml").exists() and content_file("personas/pari.yaml").exists()


def test_fact_sheet_has_the_approved_facts_and_no_figures_or_claims():
    data = facts()
    ids = {f["id"] for f in data["facts"]}
    assert {"free_visit", "financing", "end_to_end", "after_sales", "structural_check", "wind", "weather",
            "customers", "competitor"} <= ids
    banned = ["₹", "%", "GST", "guarantee", "गारंटी", "discount", "डिस्काउंट", "insurance", "बीमा", "limited", "सीमित"]
    for fact in data["facts"]:
        if fact["id"] not in {"since", "team", "rating", "lifespan", "wind"}:  # the only figures Ashwin approved (2026-11-28)
            assert not re.search(r"[0-9०-९]", fact["text"]), fact["id"]
        for word in banned:
            assert word.lower() not in fact["text"].lower(), (fact["id"], word)
    text = " ".join(f["text"] for f in data["facts"])
    assert "IIT Bombay" in text and "grid backup" in text and "commitment" in text and "संतुष्ट" in text


def test_fact_sheet_slots_match_the_scripted_slot_times():
    slots = facts()["slots"]
    assert [s["label"] for s in slots] == ["सुबह", "दोपहर", "शाम"]
    assert [s["digits"] for s in slots] == [["9:30", "11:30"], ["12:30", "2:30"], ["4", "6"]]


def test_persona_has_style_rules_and_good_and_bad_examples():
    data = persona()
    assert data["name"] == "Pari"
    style = " ".join(data["style"])
    for rule in ["ONE or TWO short sentences", "Devanagari", "MUST end with that question", "never claim to be a human".capitalize(),
                 "confirmed"]:
        assert rule.lower() in (style + data["voice"]).lower() or rule.lower() in style.lower(), rule
    assert len(data["good_examples"]) >= 4 and len(data["bad_examples"]) >= 5
    for ex in data["good_examples"]:
        assert not re.search(r"[0-9०-९]", ex["reply"]) and "?" in ex["reply"] and ex["reply"].rstrip().endswith("?")
        assert len(re.split(r"(?<=[.?!।])\s+", ex["reply"].strip())) <= 3
        assert not re.search(r"\b(AI|robot)\b", ex["reply"])
    assert all(ex["why"] for ex in data["bad_examples"])


def test_persona_tells_the_responder_to_write_bill_in_devanagari_and_keep_solar_latin():
    style = " ".join(persona()["style"])
    assert 'Write "bill" as बिल in Devanagari' in style and 'Keep "solar" in Latin letters' in style
    for ex in persona()["good_examples"]:
        assert not re.search(r"(?i)\bbills?\b", ex["reply"]), ex["reply"]  # the examples it copies from
