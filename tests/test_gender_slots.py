"""TECH-90: one script for every persona, gender slots {g:FEMININE|MASCULINE}."""
import copy
import difflib

import pytest
import yaml

import voice_agent.script_store as ss
from voice_agent.call_options import CallOptions
from voice_agent.gender_slots import ANY, content_problems, has_slots, render_data, render_slots, slot_problems
from voice_agent.lines import LineLibrary, content_file, content_path
from voice_agent.objections import ObjectionLibrary

F, M = "female", "male"
SLOTTED = "मैं आपकी मदद कर {g:सकती|सकता} हूँ, बाकी मैं कल {g:बताऊँगी|बताऊँगा}।"


def test_a_slot_renders_by_the_gender_of_the_persona():
    assert render_slots(SLOTTED, F) == "मैं आपकी मदद कर सकती हूँ, बाकी मैं कल बताऊँगी।"
    assert render_slots(SLOTTED, M) == "मैं आपकी मदद कर सकता हूँ, बाकी मैं कल बताऊँगा।"
    assert render_slots("{name} जी, {agent} बोल रही हूँ", F) == "{name} जी, {agent} बोल रही हूँ"  # other placeholders are left to the library
    assert render_data({"a": [SLOTTED, 3], "b": {"c": SLOTTED}}, M)["b"]["c"].endswith("बताऊँगा।")


def test_the_validator_flags_a_gendered_first_person_form_outside_a_slot():
    assert slot_problems(SLOTTED) == []
    assert slot_problems("मैं बता सकती हूँ") and slot_problems("मैं बता सकता हूँ") and slot_problems("मैं कल बताऊँगा")
    assert slot_problems("मैं {g:बता रही|बता रहा} हूँ और कर सकती हूँ")  # one of the two is still bare
    assert slot_problems("मैं समझ गया हूँ") and slot_problems("मैं समझी")
    assert slot_problems("आप तय करती हैं, यह team देखती है") == []  # not the speaker's own forms
    assert slot_problems("मैं उन्हें बता {g:देती|देता} हूँ") == []  # the slot is not read as the bare "बता हूँ"


def test_the_validator_flags_a_slot_with_its_halves_swapped_or_malformed():
    assert any("feminine half" in p for p in slot_problems("मैं कर {g:सकता|सकती} हूँ"))
    assert slot_problems("मैं {g:सकती} हूँ")


def test_a_script_line_with_a_slot_is_spoken_in_each_personas_grammar(tmp_path):
    data = {"lines": [{"id": "x", "tone": "calm", "text": {"normal": ["{agent} बोल रही हूँ, मैं मदद कर {g:सकती|सकता} हूँ"]}}], "faq": []}
    data["lines"][0]["text"]["normal"][0] = "{agent} से मैं मदद कर {g:सकती|सकता} हूँ"
    f = LineLibrary.from_data(copy.deepcopy(data), "v", tmp_path, "Pari", gender=F)
    m = LineLibrary.from_data(copy.deepcopy(data), "v", tmp_path, "Rohit", gender=M)
    assert f.line("x").text == "Pari से मैं मदद कर सकती हूँ" and m.line("x").text == "Rohit से मैं मदद कर सकता हूँ"
    assert f.script["hash"] == m.script["hash"]  # one script, one hash
    assert f.pool("x") == ["x"] and m.pool("x") == ["x"]  # no braces left after rendering: still a static (recordable) line, keyed by the rendered text


def to_male(text: str) -> str:
    """The masculine copy of a feminine text: the converter of the reply writer, plus the forms it does not know (समझी, ऊँगी)."""
    from voice_agent.reply_writer.gender import to_gender

    return to_gender(text, M).replace("समझी", "समझा").replace("ऊँगी", "ऊँगा")


def slotted_from(pari: dict, rohit: dict) -> dict:
    """A slotted script from a feminine and a masculine copy (word diff; the validator and the renders prove it)."""
    out = copy.deepcopy(pari)
    out.pop("persona", None)
    out["persona"] = ANY
    by_id = {e["id"]: e for e in rohit["lines"] + rohit.get("faq", [])}
    for e in out["lines"] + out.get("faq", []):
        for mood, variants in e["text"].items():
            for i, f in enumerate(variants):
                m = by_id[e["id"]]["text"][mood][i]
                if f == m:
                    continue
                sm = difflib.SequenceMatcher(None, f.split(" "), m.split(" "), autojunk=False)
                words = []
                for op, i1, i2, j1, j2 in sm.get_opcodes():
                    words += f.split(" ")[i1:i2] if op == "equal" else ["{g:%s|%s}" % (" ".join(f.split(" ")[i1:i2]), " ".join(m.split(" ")[j1:j2]))]
                variants[i] = " ".join(words)
    return out


def test_one_slotted_script_renders_the_exact_text_of_both_copies():
    base = render_data(yaml.safe_load(content_file("v10_own/lead_qualification.yaml").read_text(encoding="utf-8")), F)  # (the live file is already slotted: its feminine render is the Pari text)
    male = copy.deepcopy(base)
    for e in male["lines"] + male.get("faq", []):  # the masculine copy of the same wording
        e["text"] = {mood: [to_male(t) for t in vs] for mood, vs in e["text"].items()}
    slotted = slotted_from(base, male)
    assert content_problems(slotted) == []
    assert render_data(slotted, F)["lines"] == base["lines"] and render_data(slotted, F)["faq"] == base["faq"]
    assert render_data(slotted, M)["lines"] == male["lines"] and render_data(slotted, M)["faq"] == male["faq"]
    assert any(has_slots(t) for e in slotted["lines"] for vs in e["text"].values() for t in vs)


@pytest.fixture
def store():
    s = ss.ScriptStore(ss.MemoryRepo())
    s.seed(content_path())
    return s


def slotted_script():
    base = yaml.safe_load(content_file("v7/lead_qualification.yaml").read_text(encoding="utf-8"))
    male = copy.deepcopy(base)
    for e in male["lines"] + male.get("faq", []):
        e["text"] = {mood: [to_male(t) for t in vs] for mood, vs in e["text"].items()}
    return slotted_from(base, male)


def make_live(store, version):
    store.mark(version, "candidate", note="checks", by="checks")
    store.mark(version, "stable", note="tested", by="Ashwin")
    return store.set_live(version)


def test_a_slotted_script_imports_without_a_persona_and_serves_every_persona(store, tmp_path):
    store.import_content(slotted_script(), "9.0.0", note="slotted")
    make_live(store, "9.0.0")
    assert store.live("pari")["version"] == "9.0.0" and store.live("rohit")["version"] == "9.0.0"
    pari = store.live_scripts("rohit")
    assert [s["version"] for s in pari] == ["9.0.0"]
    live = ss.LiveScript(store)
    f = live.library("v", tmp_path, "Pari", persona="pari")
    m = live.library("v", tmp_path, "Rohit", persona="rohit")
    assert f.script == m.script
    texts_f = [t for l, _, _, _, t in f.all_static()]
    texts_m = [t for l, _, _, _, t in m.all_static()]
    assert not any(has_slots(t) for t in texts_f + texts_m)
    assert texts_f != texts_m  # each persona has its own rendered (and so its own recorded) text


def test_a_persona_script_wins_over_a_slotted_one_in_the_same_family(store):
    store.import_content(slotted_script(), "9.0.0", note="slotted")
    make_live(store, "9.0.0")
    rohit = yaml.safe_load(content_file("v7/lead_qualification.yaml").read_text(encoding="utf-8"))
    rohit["persona"] = "rohit"
    store.import_content(rohit, "9.1.0", note="rohit copy")
    make_live(store, "9.1.0")
    assert store.live("rohit")["version"] == "9.1.0" and store.live("pari")["version"] == "9.0.0"


def test_a_slotted_script_with_a_bare_gendered_form_is_refused(store):
    bad = slotted_script()
    bad["lines"][0]["text"]["normal"][0] += " मैं बता सकती हूँ"
    with pytest.raises(ss.Invalid, match="outside"):
        store.import_content(bad, "9.0.0", note="bad")


def test_editing_a_slotted_script_needs_slots(store):
    store.import_content(slotted_script(), "9.0.0", note="slotted")
    line = next(e["id"] for e in store.get("9.0.0")["content"]["lines"] if e["id"] == "ask_bill")
    ok = store.edit("9.0.0", [{"line_id": line, "mood": "normal", "index": 0, "text": "मैं पूछ {g:रही|रहा} हूँ, आपका बिल कितना आता है?"}], "n", "t")
    assert ok["version"].startswith("9.0.")
    with pytest.raises(ss.Invalid):
        store.edit(ok["version"], [{"line_id": line, "mood": "normal", "index": 0, "text": "मैं पूछ रहा हूँ, आपका बिल कितना आता है?"}], "n", "t")


def test_the_call_options_accept_a_slotted_script_for_any_persona(store):
    store.import_content(slotted_script(), "9.0.0", note="slotted")
    make_live(store, "9.0.0")
    opts = CallOptions(store=store)
    assert opts._check_script({"script_version": "9.0.0", "persona": "rohit"}) is None
    assert opts._check_script({"script_version": "9.0.0", "persona": "pari"}) is None
    assert opts._check_script({"persona": "rohit"}) is None
    scripts = opts._scripts()
    assert {p["id"]: p["default_script"] for p in scripts["personas"]}["rohit"] == "9.0.0"


def test_a_library_row_with_a_slot_is_said_in_the_persona_of_the_call():
    lib = ObjectionLibrary.__new__(ObjectionLibrary)
    lib.persona, lib.gender = None, F
    assert lib._spoken("मैं समझ {g:सकती|सकता} हूँ") == "मैं समझ सकती हूँ"
    male = lib.for_persona("rohit")
    assert male.gender == M and male._spoken("मैं समझ {g:सकती|सकता} हूँ") == "मैं समझ सकता हूँ"
    with pytest.raises(ValueError):
        ObjectionLibrary._entry("price", "rebuttal", "मैं बता {g:सकता|सकती} हूँ", ["all"], "approved", "t")
