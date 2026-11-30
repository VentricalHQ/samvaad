import json

import pytest

from voice_agent.nlu import parsers
from voice_agent.nlu.parsers import parse_objection
from voice_agent.objections import ObjectionLibrary, claims_check


@pytest.fixture(autouse=True)
def _clean_parsers():
    parsers.set_library_examples([], [])
    yield
    parsers.set_library_examples([], [])


def lib(tmp_path, seed=None):
    return ObjectionLibrary(tmp_path, seed_path=seed, rng_seed=1)


def test_claims_check_blocks_figures_and_promises():
    for text in ["सिर्फ 5000 रुपये", "सिर्फ ५००० में", "₹500 बचेंगे", "40% बचत", "100% guarantee", "गारंटी है", "extra discount",
                 "छूट मिलेगी", "आपका visit confirmed है", "कन्फर्म्ड है"]:
        assert claims_check(text), text
    assert claims_check("हम पहले छत देखते हैं और फिर आराम से समझाते हैं") is None


def test_add_validates_and_checks_claims_on_rebuttals_only(tmp_path):
    L = lib(tmp_path)
    with pytest.raises(ValueError, match="type"):
        L.add("Weather!", "example", "x")
    with pytest.raises(ValueError, match="kind"):
        L.add("price", "joke", "x")
    with pytest.raises(ValueError, match="text"):
        L.add("price", "example", "  ")
    with pytest.raises(ValueError, match="flows"):
        L.add("price", "example", "x", flows=[])
    with pytest.raises(ValueError, match="number|price"):
        L.add("price", "rebuttal", "सिर्फ ₹500 महीना")
    e = L.add("price", "example", "bahut kharcha hai bhai 5000 ka")  # a customer's words may hold digits
    assert e["status"] == "approved" and e["flows"] == ["all"] and e["created_by"] == "console" and e["id"]
    with pytest.raises(ValueError, match="duplicate"):
        L.add("price", "example", "Bahut kharcha hai bhai 5000 ka")


def test_update_approve_delete_and_persistence(tmp_path):
    L = lib(tmp_path)
    s = L.add("price", "example", "kharcha zyada", status="suggested", created_by="ai")
    assert L.update(s["id"], status="approved")["status"] == "approved"
    with pytest.raises(ValueError):
        L.update(s["id"], status="bogus")
    r = L.add("trust", "rebuttal", "हम समझते हैं")
    with pytest.raises(ValueError, match="guarantee|गारंटी"):
        L.update(r["id"], text="पूरी गारंटी")
    assert lib(tmp_path).get(s["id"])["text"] == "kharcha zyada"  # reloaded from objections.json
    assert L.delete(s["id"]) and not L.delete(s["id"]) and L.get(s["id"]) is None
    with pytest.raises(KeyError):
        L.update("nope", text="x")


def test_every_change_is_audited_append_only(tmp_path):
    L = lib(tmp_path)
    e = L.add("price", "example", "kharcha zyada")
    L.update(e["id"], text="kharcha bahut zyada")
    L.delete(e["id"])
    rows = [json.loads(x) for x in (tmp_path / "objections_audit.jsonl").read_text().splitlines()]
    assert [r["action"] for r in rows] == ["add", "update", "delete"] and rows[1]["before"]["text"] == "kharcha zyada"
    assert all(r["id"] == e["id"] and r["at"] for r in rows)


def test_seeded_once_from_yaml(tmp_path):
    seed = tmp_path / "seed.yaml"
    seed.write_text("- {type: price, kind: example, text: mehenga hai}\n- {type: price, kind: negative, text: bill mehenga aata hai}\n")
    L = ObjectionLibrary(tmp_path / "d", seed_path=seed)
    assert len(L.items()) == 2 and all(i["status"] == "approved" and i["flows"] == ["all"] and i["created_by"] == "seed" for i in L.items())
    L.delete(L.items()[0]["id"])
    assert len(ObjectionLibrary(tmp_path / "d", seed_path=seed).items()) == 1  # not re-seeded over an existing file


def test_filters(tmp_path):
    L = lib(tmp_path)
    L.add("price", "example", "a b"), L.add("trust", "example", "c d", status="suggested"), L.add("trust", "rebuttal", "e f")
    assert len(L.items(type="trust")) == 2 and len(L.items(kind="rebuttal")) == 1 and len(L.items(status="suggested")) == 1


def test_approved_examples_teach_the_parsers_and_negatives_veto(tmp_path):
    L = lib(tmp_path)
    assert parse_objection("yeh toh paisa vasool nahi lagta") is None
    L.add("price", "example", "paisa vasool nahi lagta")
    L.add("monsoon", "example", "barsaat mein kya hoga", status="suggested")  # not approved: ignored
    assert parse_objection("yeh toh paisa vasool nahi lagta") == "price"
    assert parse_objection("barsaat mein kya hoga") is None
    assert parse_objection("panel mehenga aata hai isliye dekh raha hoon") == "price"  # built-in keyword
    L.add("price", "negative", "mehenga aata hai isliye dekh raha")
    assert parse_objection("panel mehenga aata hai isliye dekh raha hoon") is None
    L.delete(L.items(kind="example", type="price")[0]["id"])
    assert parse_objection("yeh toh paisa vasool nahi lagta") is None  # the parsers follow the library


def test_similar_ranks_approved_examples_by_token_overlap(tmp_path):
    L = lib(tmp_path)
    L.add("price", "example", "solar bahut mehenga hota hai")
    L.add("monsoon", "example", "baarish mein panel chalega kya")
    L.add("trust", "example", "bharosa nahi hai", status="suggested")
    L.add("trust", "rebuttal", "solar mehenga hai ya nahi")  # not an example
    out = L.similar("solar kitna mehenga hai", k=5)
    assert [e["type"] for e in out] == ["price"] and L.similar("zzz qqq") == []
    assert len(L.similar("hai", k=1)) <= 1


def test_pick_gives_an_approved_text_for_the_flow(tmp_path):
    L = lib(tmp_path)
    assert L.pick("price", "rebuttal") is None
    L.add("price", "rebuttal", "हम समझते हैं, visit पर सब समझा देंगे", flows=["lead_qualification"])
    L.add("price", "rebuttal", "other flow only", flows=["solar_renewal"])
    L.add("price", "rebuttal", "suggested one", status="suggested")
    assert L.pick("price", "rebuttal", flow="lead_qualification") == "हम समझते हैं, visit पर सब समझा देंगे"
    assert L.pick("price", "rebuttal", flow="solar_renewal") in ("other flow only",)
    assert L.pick("price", "reassure") is None


def test_open_library_seeds_from_the_shipped_content(tmp_path):
    from voice_agent.config import Settings
    from voice_agent.objections import open_library

    L = open_library(Settings(sarvam_api_key="x", data_dir=tmp_path))
    assert len(L.items(kind="example")) >= 100 and L.items(kind="negative") and (tmp_path / "objections.json").exists()
    assert parse_objection("bijli ka bill bahut zyada aata hai") is None  # a seeded look-alike


# ---- seeding that migrates an existing file

def seed_file(tmp_path, rows):
    import yaml

    p = tmp_path / "seed.yaml"
    p.write_text(yaml.safe_dump(rows, allow_unicode=True), encoding="utf-8")
    return p


def test_a_new_seed_row_is_added_to_an_existing_library_without_touching_edits(tmp_path):
    seed = seed_file(tmp_path, [{"type": "price", "kind": "example", "text": "mehenga hai"}])
    d = tmp_path / "d"
    L = ObjectionLibrary(d, seed_path=seed)
    first = L.items()[0]
    L.update(first["id"], text="bahut mehenga hai", status="approved")  # the operator edited a seeded entry
    seed_file(tmp_path, [{"type": "price", "kind": "example", "text": "mehenga hai"},
                         {"type": "price", "kind": "rebuttal", "text": "समझ सकती हूँ जी"},
                         {"type": "price", "kind": "negative", "text": "bill mehenga aata hai"}])
    L = ObjectionLibrary(d, seed_path=seed)
    texts = sorted(i["text"] for i in L.items())
    assert texts == ["bahut mehenga hai", "bill mehenga aata hai", "समझ सकती हूँ जी"]  # added, the edit kept, no duplicate of the old text
    assert len(ObjectionLibrary(d, seed_path=seed).items()) == 3  # idempotent


def test_a_deleted_seeded_entry_does_not_come_back(tmp_path):
    seed = seed_file(tmp_path, [{"type": "price", "kind": "rebuttal", "text": "समझ सकती हूँ जी"}])
    L = ObjectionLibrary(tmp_path / "d", seed_path=seed)
    L.delete(L.items()[0]["id"])
    assert ObjectionLibrary(tmp_path / "d", seed_path=seed).items() == []


def test_an_old_file_without_the_seed_record_is_migrated_without_duplicates(tmp_path):
    seed = seed_file(tmp_path, [{"type": "price", "kind": "example", "text": "mehenga hai"},
                                {"type": "price", "kind": "rebuttal", "text": "समझ सकती हूँ जी"}])
    d = tmp_path / "d"
    d.mkdir()
    import json

    (d / "objections.json").write_text(json.dumps([{"id": "old1", "type": "price", "flows": ["all"], "kind": "example",
                                                   "text": "Mehenga hai", "status": "approved", "created_by": "seed",
                                                   "updated_at": "2026-11-26T00:00:00+00:00"}]), encoding="utf-8")
    L = ObjectionLibrary(d, seed_path=seed)
    assert sorted((i["kind"], i["text"]) for i in L.items()) == [("example", "Mehenga hai"), ("rebuttal", "समझ सकती हूँ जी")]


def test_the_shipped_seed_has_the_bots_rebuttals_and_reassurances_and_the_look_alikes(tmp_path):
    from voice_agent.config import Settings
    from voice_agent.objections import open_library

    L = open_library(Settings(sarvam_api_key="x", data_dir=tmp_path))
    rebuttals, reassures = L.items(kind="rebuttal"), L.items(kind="reassure")
    from voice_agent.objections import TYPES

    assert {i["type"] for i in rebuttals} >= set(TYPES)  # (and the answers of the Q&A topics)
    assert {i["type"] for i in reassures} == {"price", "monsoon", "maintenance", "roof_safety", "trust"}
    assert all(i["status"] == "approved" and i["flows"] == ["all"] for i in rebuttals + reassures)
    assert len(L.items(kind="negative")) >= 30
