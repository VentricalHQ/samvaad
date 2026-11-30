"""The script store: versions in Postgres (or in memory for the tests), edits that make new versions, validation, going live."""
import copy
import os
import uuid

import pytest
import yaml

from voice_agent import script_store as ss
from voice_agent.lines import LineLibrary, audio_key, content_path

PG = os.environ.get("TEST_DATABASE_URL")


@pytest.fixture(params=["memory", pytest.param("postgres", marks=pytest.mark.skipif(not PG, reason="TEST_DATABASE_URL not set"))])
def store(request):
    if request.param == "memory":
        repo = ss.MemoryRepo()
    else:
        repo = ss.PgRepo(PG, schema=f"t_{uuid.uuid4().hex[:8]}")
    s = ss.ScriptStore(repo)
    s.seed(content_path())
    yield s
    if request.param == "postgres":
        repo.drop()


def edit(store, changes, base=None, **kw):
    return store.edit(base or store.latest()["version"], changes, kw.pop("note", "n"), kw.pop("author", "t"), **kw)


def set_text(line_id, text, mood="normal", index=0):
    return {"line_id": line_id, "mood": mood, "index": index, "text": text}



def stable(store, version, note="tested"):
    """draft -> candidate -> stable, as the checks and then a person would mark it."""
    store.mark(version, "candidate", note="checks passed", by="checks")
    return store.mark(version, "stable", note=note, by="Ashwin")


def test_the_yaml_is_seeded_as_1_0_0_and_is_live(store):
    versions = store.versions()
    assert [v["version"] for v in versions] == ["1.0.0"] and versions[0]["is_live"] is True
    assert versions[0]["hash"] == store.live()["hash"] and versions[0]["parent"] is None


def test_seeding_twice_changes_nothing(store):
    store.seed(content_path())
    assert len(store.versions()) == 1


def test_a_text_edit_makes_a_patch_version_and_never_changes_the_old_one(store):
    before = copy.deepcopy(store.get("1.0.0")["content"])
    new = edit(store, [set_text("ask_bill", "और आपका महीने का बिजली बिल लगभग कितना आता है, बताइए?")])
    assert new["version"] == "1.0.1" and new["parent"] == "1.0.0" and new["is_live"] is False
    assert store.get("1.0.0")["content"] == before
    assert store.get("1.0.1")["content"] != before and store.get("1.0.1")["hash"] != store.get("1.0.0")["hash"]
    assert store.live()["version"] == "1.0.0"  # a save never changes what calls use


def test_adding_or_removing_a_variant_is_a_minor_bump(store):
    removed = edit(store, [{"op": "remove", "line_id": "ask_bill", "mood": "normal", "index": 0}])
    assert removed["version"] == "1.1.0"
    added = edit(store, [{"op": "add", "line_id": "ask_bill", "mood": "normal", "text": "महीने का बिजली बिल लगभग कितना आता है?"}])
    assert added["version"] == "1.2.0"
    with pytest.raises(ss.Invalid):  # three is the most a mood holds
        edit(store, [{"op": "add", "line_id": "ask_bill", "mood": "normal", "text": "बिजली का बिल हर महीने कितना आता है?"}])


def test_a_stale_base_version_is_a_conflict(store):
    edit(store, [set_text("ask_bill", "और आपका महीने का बिजली बिल लगभग कितना आता है, बताइए?")])
    with pytest.raises(ss.Conflict) as err:
        store.edit("1.0.0", [set_text("ask_bill", "महीने का बिल कितना आता है?")], "n", "t")
    assert err.value.latest == "1.0.1"


def test_going_live_is_explicit_and_only_one_version_is_live(store):
    edit(store, [set_text("ask_bill", "और आपका महीने का बिजली बिल लगभग कितना आता है, बताइए?")])
    stable(store, "1.0.1")
    store.set_live("1.0.1")
    assert [v["version"] for v in store.versions() if v["is_live"]] == ["1.0.1"]
    store.set_live("1.0.0", rollback=True)  # a rollback is the same step on an older version
    assert store.live()["version"] == "1.0.0"
    with pytest.raises(KeyError):
        store.set_live("9.9.9")


def invalid(store, changes, **kw):
    with pytest.raises(ss.Invalid) as err:
        edit(store, changes, **kw)
    return err.value.errors


def reasons(errors, line_id):
    return " | ".join(r for e in errors if e["line_id"] == line_id for r in e["reasons"])


def test_placeholders_must_be_kept(store):
    errors = invalid(store, [set_text("greet_identity", "हेलो, नमस्ते! क्या मेरी बात जी से हो रही है?")], confirm_locked=True)
    assert "{name}" in reasons(errors, "greet_identity")


def test_numbers_prices_and_promises_are_refused(store):
    errors = invalid(store, [set_text("ask_bill", "महीने का बिल 3000 से ज़्यादा आता है क्या?")])
    assert reasons(errors, "ask_bill")
    assert reasons(invalid(store, [set_text("ask_bill", "हम आपका बिल गारंटी से शून्य कर देंगे, कितना आता है?")]), "ask_bill")


def test_long_lines_are_refused(store):
    long = " ".join(["बहुत"] * 24) + " कितना आता है?"
    assert "words" in reasons(invalid(store, [set_text("ask_bill", long)]), "ask_bill")


def test_masculine_first_person_is_refused(store):
    assert "feminine" in reasons(invalid(store, [set_text("ask_bill", "मैं पूछ रहा हूँ, बिल कितना आता है?")]), "ask_bill").lower()


def test_a_locked_line_needs_confirm_locked(store):
    text = "नमस्ते! {name} जी से बात हो रही है न?"
    assert "locked" in reasons(invalid(store, [set_text("greet_identity", text)]), "greet_identity").lower()
    assert edit(store, [set_text("greet_identity", text)], confirm_locked=True)["version"] == "1.1.0"  # (a locked line's meaning: minor)


def test_errors_are_given_per_line_and_nothing_is_saved(store):
    errors = invalid(store, [set_text("ask_bill", "बिल 3000 आता है क्या?"), set_text("ask_meter", "मैं पूछ रहा हूँ, meter किसके नाम पर है?")])
    assert {e["line_id"] for e in errors} == {"ask_bill", "ask_meter"}
    assert [v["version"] for v in store.versions()] == ["1.0.0"]


def test_unknown_lines_and_variants_and_empty_edits_are_refused(store):
    assert "unknown" in reasons(invalid(store, [set_text("no_such_line", "ठीक है")]), "no_such_line").lower()
    assert reasons(invalid(store, [set_text("ask_bill", "x", index=9)]), "ask_bill")
    same = store.get("1.0.0")["content"]["lines"]
    text = next(e for e in same if e["id"] == "ask_bill")["text"]["normal"][0]
    assert invalid(store, [set_text("ask_bill", text)], note="nothing")


def test_a_mood_cannot_be_left_without_variants_and_normal_always_stays(store):
    line = next(e for e in store.get("1.0.0")["content"]["lines"] if e["id"] == "close_offer")
    for _ in range(len(line["text"]["normal"])):
        try:
            edit(store, [{"op": "remove", "line_id": "close_offer", "mood": "normal", "index": 0}])
        except ss.Invalid as err:
            assert "at least one" in reasons(err.errors, "close_offer")
            return
    pytest.fail("the last normal variant was removed")


def test_the_view_groups_lines_by_stage_with_flags(store):
    view = store.view("1.0.0")
    stages = {g["stage"]: g for g in view["groups"]}
    assert view["editable"] is True and view["version"] == "1.0.0"
    bill = next(l for l in stages["bill"]["lines"] if l["id"] == "ask_bill")
    assert bill["locked"] is False and bill["variants"]["normal"] and bill["placeholders"] == []
    greet = next(l for g in view["groups"] for l in g["lines"] if l["id"] == "greet_identity")
    assert greet["locked"] is True and greet["placeholders"] == ["name"]
    assert sum(len(g["lines"]) for g in view["groups"]) == len(store.get("1.0.0")["content"]["lines"]) + len(store.get("1.0.0")["content"]["faq"])


def test_the_diff_between_two_versions_lists_changed_lines(store):
    edit(store, [set_text("ask_bill", "और आपका महीने का बिजली बिल लगभग कितना आता है, बताइए?")])
    d = store.diff("1.0.0", "1.0.1")
    assert [c["id"] for c in d["changed"]] == ["ask_bill"] and d["added"] == [] and d["removed"] == []
    assert any("बताइए" in t for t in d["changed"][0]["added"])


def test_import_adds_a_version_that_is_not_live(store):
    data = yaml.safe_load(content_path().read_text(encoding="utf-8"))
    data["lines"][0]["text"]["normal"][0] += " जी"
    meta = store.import_content({"lines": data["lines"], "faq": data["faq"]}, "2.0.0", note="v2", author="platform-cc")
    assert meta["version"] == "2.0.0" and meta["is_live"] is False and store.live()["version"] == "1.0.0"
    with pytest.raises(ss.Invalid):
        store.import_content({"lines": data["lines"], "faq": data["faq"]}, "2.0.0", note="again", author="x")  # a version is never overwritten
    assert store.latest()["version"] == "2.0.0"


def test_the_live_version_builds_the_library_for_a_new_call_and_a_running_call_keeps_its_own(store, tmp_path):
    live = ss.LiveScript(store, ss.baseline_texts(content_path(), "Pari"))
    running = live.library("v", tmp_path, "Pari")
    assert running.script["version"] == "1.0.0"
    edit(store, [set_text("ask_bill", "और आपका महीने का बिजली बिल लगभग कितना आता है, बताइए?")])
    stable(store, "1.0.1")
    store.set_live("1.0.1")
    new_call = live.library("v", tmp_path, "Pari")
    assert new_call.script["version"] == "1.0.1" and "बताइए" in new_call.line("ask_bill").text
    assert running.script["version"] == "1.0.0" and "बताइए" not in running.line("ask_bill").text


def test_a_read_only_store_serves_the_yaml_and_refuses_edits():
    s = ss.ScriptStore(ss.MemoryRepo(), editable=False)
    s.seed(content_path())
    assert s.view("1.0.0")["editable"] is False and s.live()["version"] == "1.0.0"
    with pytest.raises(ss.ReadOnly):
        s.edit("1.0.0", [set_text("ask_bill", "बिल कितना आता है?")], "n", "t")
    with pytest.raises(ss.ReadOnly):
        s.set_live("1.0.0")


# ---------------------------------------------------------------- audio is never stale

def make_wav(path):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(b"RIFF")


def lib_with_audio(tmp_path, data, baseline):
    lib = LineLibrary.from_data(data, "v", tmp_path, baseline=baseline)
    return lib


def test_a_wav_is_played_only_for_the_text_it_was_made_from(tmp_path):
    data = yaml.safe_load(content_path().read_text(encoding="utf-8"))
    base = ss.baseline_texts(content_path(), "Pari")
    text = next(e for e in data["lines"] if e["id"] == "ask_bill")["text"]["normal"][0]
    wav = tmp_path / "v" / "ask_bill__normal__0.wav"
    make_wav(wav)
    assert lib_with_audio(tmp_path, data, None).line("ask_bill").audio_path == wav  # the packaged yaml: legacy wavs are trusted
    assert lib_with_audio(tmp_path, data, base).line("ask_bill").audio_path == wav  # text still the packaged one
    edited = copy.deepcopy(data)
    next(e for e in edited["lines"] if e["id"] == "ask_bill")["text"]["normal"][0] = text + " जी"
    assert lib_with_audio(tmp_path, edited, base).line("ask_bill", ).audio_path is None  # edited: never the old wav
    tone = next(e for e in data["lines"] if e["id"] == "ask_bill")["tone"]
    (tmp_path / "v" / "ask_bill__normal__0.wav.key").write_text(audio_key(tone, text + " जी"), encoding="utf-8")
    assert lib_with_audio(tmp_path, edited, base).line("ask_bill").audio_path == wav  # a key that matches the new text is trusted
    assert lib_with_audio(tmp_path, data, None).line("ask_bill").audio_path is None  # and a key that does not match the old text is stale


# ---------------------------------------------------------------- the import command

def test_the_import_command_needs_the_database(monkeypatch):
    monkeypatch.delenv("DATABASE_URL", raising=False)
    monkeypatch.setattr("dotenv.load_dotenv", lambda *a, **k: None)
    with pytest.raises(SystemExit, match="DATABASE_URL"):
        ss.main(["import", str(content_path()), "--version", "2.0.0"])


def test_the_import_command_adds_a_version_that_is_not_live(store, monkeypatch, capsys):
    monkeypatch.setenv("DATABASE_URL", "postgresql://unused")
    monkeypatch.setattr(ss, "open_store", lambda *a, **k: store)
    from voice_agent.lines import content_file

    v2 = str(content_file("v2/lead_qualification.yaml"))
    version = str(yaml.safe_load(open(v2, encoding="utf-8"))["script_version"])  # (the file says which version it is)
    assert ss.main(["import", v2, "--version", version, "--note", "script v2"]) == 0
    assert f"imported {version}" in capsys.readouterr().out
    assert store.live()["version"] == "1.0.0" and store.get(version)["note"] == "script v2"
    with pytest.raises(SystemExit, match="not imported"):
        ss.main(["import", v2, "--version", version])
    assert ss.main(["list"]) == 0


def test_script_v2_changed_lines_go_to_live_speech_and_unchanged_ones_keep_their_wav(tmp_path):
    """With a wav for every variant of 1.0.0 on disk, a 2.0.0 library (baseline = the packaged 1.0.0) plays a wav only where the text is
    unchanged: no 'delete the stale wavs' step is needed."""
    from voice_agent.lines import content_file

    v1 = yaml.safe_load(content_path().read_text(encoding="utf-8"))
    v2 = yaml.safe_load(content_file("v2/lead_qualification.yaml").read_text(encoding="utf-8"))
    base = ss.baseline_texts(content_path(), "Pari")
    for (line_id, mood, n), text in base.items():
        if "{" not in text:
            make_wav(tmp_path / "v" / f"{line_id}__{mood}__{n}.wav")
    lib = LineLibrary.from_data({"lines": v2["lines"], "faq": v2["faq"]}, "v", tmp_path, "Pari", baseline=base)
    changed = same = 0
    for line_id, e in lib._entries.items():
        for mood, variants in e["text"].items():
            for n, text in enumerate(variants):
                if "{" in text:
                    continue
                wav = tmp_path / "v" / f"{line_id}__{mood}__{n}.wav"
                audio = lib._audio_ok(wav, line_id, mood, n, e["tone"], text)
                if base.get((line_id, mood, n)) == text:
                    same += audio
                else:
                    assert audio is False, (line_id, mood, n)  # reworded or new: never an old wav
                    changed += 1
    assert changed > 50 and same > 20


def test_script_v2_imports_as_2_0_0_not_live_and_runs_the_v2_flow_when_made_live(store, tmp_path):
    import asyncio

    from voice_agent.lines import content_file
    from voice_agent.textsim import TextCall, offline_interpret

    data = yaml.safe_load(content_file("v2/lead_qualification.yaml").read_text(encoding="utf-8"))
    meta = store.import_content({"lines": data["lines"], "faq": data["faq"]}, "2.0.0", note="script v2", author="platform-cc")
    assert meta["is_live"] is False and store.live()["version"] == "1.0.0"
    assert store.view("2.0.0")["editable"] is True and len(store.diff("1.0.0", "2.0.0")["changed"]) > 30
    live = ss.LiveScript(store, ss.baseline_texts(content_path(), "Pari"))
    assert live.library("v", tmp_path, "Pari").script["version"] == "1.0.0"
    stable(store, "2.0.0")
    store.set_live("2.0.0")
    lines = live.library("v", tmp_path, "Pari")
    call = TextCall("Pankaj", lines, offline_interpret)
    call.start()
    asyncio.run(call.say("haan"))
    r = asyncio.run(call.say("haan"))
    assert call.controller._v2 and [u.line_id for u in r.utterances] == ["pitch_visit", "ask_bill"]
    assert call.record.script["version"] == "2.0.0"
    store.set_live("1.0.0", rollback=True)  # the rollback


# ---------------------------------------------------------------- semantic versioning: the server decides the bump

def test_a_wording_edit_is_a_patch_with_its_reason_stored(store):
    new = edit(store, [set_text("ask_bill", "और आपका महीने का बिजली बिल लगभग कितना आता है, बताइए?")])
    assert new["version"] == "1.0.1" and new["bump_reason"].startswith("patch") and "wording" in new["bump_reason"]
    assert store.versions()[0]["bump_reason"] == new["bump_reason"]


def test_a_new_variant_or_a_new_mood_is_a_minor_bump(store):
    removed = edit(store, [{"op": "remove", "line_id": "ask_bill", "mood": "normal", "index": 0}])
    assert removed["version"] == "1.1.0" and removed["bump_reason"].startswith("minor")
    added = edit(store, [{"op": "add", "line_id": "ask_bill", "mood": "normal", "text": "महीने का बिजली बिल लगभग कितना आता है?"}])
    assert added["version"] == "1.2.0" and "new variant" in added["bump_reason"]
    mood = edit(store, [{"op": "add", "line_id": "ask_bill", "mood": "after_pitch", "text": "उसके लिए, बिल लगभग कितना आता है?"}])
    assert mood["version"] == "1.3.0" and "new mood" in mood["bump_reason"]


def test_a_meaning_change_to_a_locked_line_is_minor_and_needs_the_confirmation(store):
    new = edit(store, [set_text("greet_identity", "नमस्ते! {name} जी से बात हो रही है न?")], confirm_locked=True)
    assert new["version"] == "1.1.0" and "locked" in new["bump_reason"]


def test_an_edit_with_minor_and_patch_changes_is_one_minor_bump_and_never_a_major(store):
    new = edit(store, [set_text("ask_bill", "और आपका महीने का बिजली बिल लगभग कितना आता है, बताइए?"),
                       {"op": "remove", "line_id": "ask_meter", "mood": "normal", "index": 0}])
    assert new["version"] == "1.1.0" and new["bump_reason"].startswith("minor")


def test_a_mood_is_never_emptied_by_an_edit(store):
    line = next(e for e in store.get("1.0.0")["content"]["lines"] if e["id"] == "ask_bill")
    for mood, vs in line["text"].items():
        if len(vs) == 1:
            errors = invalid(store, [{"op": "remove", "line_id": "ask_bill", "mood": mood, "index": 0}])
            assert "at least one" in reasons(errors, "ask_bill")
            return
    pytest.skip("every mood of ask_bill has several variants")


def test_the_plan_tells_the_next_version_and_why_without_saving(store):
    plan = store.plan("1.0.0", [{"op": "add", "line_id": "ask_bill", "mood": "after_pitch", "text": "उसके लिए, बिल लगभग कितना आता है?"}])
    assert plan["next_version"] == "1.1.0" and plan["bump"] == "minor" and "new mood" in plan["reason"]
    assert [v["version"] for v in store.versions()] == ["1.0.0"]
    with pytest.raises(ss.Conflict):
        store.plan("0.9.0", [set_text("ask_bill", "x")])
    with pytest.raises(ss.Invalid):
        store.plan("1.0.0", [set_text("ask_bill", "बिल 3000 आता है क्या?")])


def test_an_import_must_be_newer_and_a_removed_line_id_needs_a_major(store):
    data = yaml.safe_load(content_path().read_text(encoding="utf-8"))
    content = {"lines": [e for e in data["lines"] if e["id"] != "ask_pending_prefix"], "faq": data["faq"]}
    with pytest.raises(ss.Invalid, match="major"):
        store.import_content(content, "1.0.1")
    with pytest.raises(ss.Invalid, match="newer than any"):
        store.import_content({"lines": data["lines"], "faq": data["faq"]}, "0.9.0")
    meta = store.import_content(content, "2.0.0", note="v2")
    assert meta["bump_reason"].startswith("major") and "ask_pending_prefix" in meta["bump_reason"]
    grown = {"lines": [*content["lines"], {"id": "brand_new", "tone": "warm", "text": {"normal": ["ठीक है जी."]}}], "faq": data["faq"]}
    with pytest.raises(ss.Invalid, match="minor"):
        store.import_content(grown, "2.0.1")
    assert store.import_content(grown, "2.1.0")["bump_reason"].startswith("minor")


# ---------------------------------------------------------------- languages: metadata, not content

HINDI = {"spoken": ["hi"], "fallback": "language_english_close", "other": "Language - Other"}


def test_a_version_states_the_languages_it_speaks_and_how_others_are_handled(store):
    assert store.versions()[0]["languages"] == HINDI and store.view("1.0.0")["languages"] == HINDI


def test_the_yaml_header_states_them_for_both_scripts_and_they_do_not_change_the_hash():
    from voice_agent.lines import content_file
    from voice_agent.script_version import script_info

    for path in (content_path(), content_file("v2/lead_qualification.yaml")):
        data = yaml.safe_load(path.read_text(encoding="utf-8"))
        assert data["languages"] == HINDI, path
        assert script_info({**data, "languages": {"spoken": ["hi", "mr"]}})["hash"] == script_info(data)["hash"]
        assert data["languages"]["fallback"] in {e["id"] for e in data["lines"]}


def test_languages_are_added_to_older_records_without_making_a_version(store):
    row = store.repo.get("1.0.0")
    store.repo.set_languages("1.0.0", {})  # a record from before the field existed
    assert store.repo.get("1.0.0")["languages"] == {}
    store.seed(content_path())  # every start backfills what is missing
    assert store.repo.get("1.0.0")["languages"] == HINDI and [v["version"] for v in store.versions()] == ["1.0.0"]
    assert store.repo.get("1.0.0")["content"] == row["content"] and store.repo.get("1.0.0")["hash"] == row["hash"]


def test_an_edit_keeps_the_languages_and_an_import_takes_the_ones_in_its_yaml(store):
    new = edit(store, [set_text("ask_bill", "और आपका महीने का बिजली बिल लगभग कितना आता है, बताइए?")])
    assert new["languages"] == HINDI
    data = yaml.safe_load(content_path().read_text(encoding="utf-8"))
    meta = store.import_content({"lines": data["lines"], "faq": data["faq"]}, "2.0.0", note="v2",
                                languages={"spoken": ["hi", "mr"], "fallback": "language_english_close", "other": "Language - Other"})
    assert meta["languages"]["spoken"] == ["hi", "mr"]


# ---------------------------------------------------------------- status: draft, candidate, stable, deprecated (metadata only)

def v2_import(store):
    data = yaml.safe_load(content_path().read_text(encoding="utf-8"))
    store.import_content({"lines": data["lines"], "faq": data["faq"]}, "1.1.0", note="more")


def metrics(calls, meeting, repeated=0, faq=0, not_interested=0):
    return {"calls": calls, "outcomes": {"meeting": meeting, "not_interested": not_interested}, "repeated_asks": repeated, "faq_misses": faq}


def test_the_seed_is_stable_and_everything_new_is_a_draft(store):
    assert {v["version"]: v["status"] for v in store.versions()} == {"1.0.0": "stable"}
    v2_import(store)
    new = edit(store, [set_text("ask_bill", "और आपका महीने का बिजली बिल लगभग कितना आता है, बताइए?")], base="1.1.0")
    assert store.get("1.1.0")["status"] == "draft" and new["status"] == "draft"


def test_status_is_metadata_the_content_hash_and_versions_do_not_change(store):
    v2_import(store)
    before = store.get("1.1.0")
    stable(store, "1.1.0")
    store.set_live("1.1.0")
    after = store.get("1.1.0")
    assert after["hash"] == before["hash"] and after["content"] == before["content"] and [v["version"] for v in store.versions()] == ["1.1.0", "1.0.0"]


def test_validation_is_advice_it_needs_twenty_calls_and_no_worse_mix_and_never_marks(store):
    v2_import(store)
    few = store.validate("1.1.0", metrics(19, 19))
    assert few["passed"] is False and "20" in " ".join(few["reasons"])
    base = metrics(40, 20, repeated=4, faq=4, not_interested=4)  # 50% booked, 0.1 repeated and 0.1 FAQ misses per call
    worse = store.validate("1.1.0", metrics(30, 10, repeated=3, faq=3, not_interested=3), base)
    assert worse["passed"] is False and any("booked" in r for r in worse["reasons"])
    repeated = store.validate("1.1.0", metrics(30, 20, repeated=30, faq=3, not_interested=3), base)
    assert repeated["passed"] is False and any("repeated" in r for r in repeated["reasons"])
    faq = store.validate("1.1.0", metrics(30, 20, repeated=3, faq=30, not_interested=3), base)
    assert faq["passed"] is False and any("FAQ" in r for r in faq["reasons"])
    good = store.validate("1.1.0", metrics(30, 20, repeated=3, faq=3, not_interested=3), base)
    assert good["passed"] is True and store.get("1.1.0")["status"] == "draft"  # advice only


def test_the_first_stable_needs_only_the_calls(store):
    v2_import(store)
    store.repo.set_meta("1.0.0", status="candidate")
    assert store.validate("1.1.0", metrics(20, 0))["passed"] is True


def test_marking_needs_a_note_and_a_person_and_the_statuses_are_known(store):
    v2_import(store)
    with pytest.raises(ss.Invalid, match="note"):
        store.mark("1.1.0", "candidate", note="", by="Ashwin")
    with pytest.raises(ss.Invalid, match="by"):
        store.mark("1.1.0", "candidate", note="fine", by="")
    with pytest.raises(ss.Invalid, match="status"):
        store.mark("1.1.0", "excellent", note="x", by="Ashwin")
    with pytest.raises(KeyError):
        store.mark("9.9.9", "candidate", note="x", by="Ashwin")
    meta = stable(store, "1.1.0", note="Ashwin checked ten calls")
    assert meta["status"] == "stable" and meta["status_note"] == "Ashwin checked ten calls" and meta["status_by"] == "Ashwin"


def test_a_stable_version_that_goes_back_to_deprecated_by_hand_keeps_its_note(store):
    meta = store.mark("1.0.0", "deprecated", note="replaced by the new flow", by="Ashwin")
    assert meta["status"] == "deprecated" and meta["status_note"] == "replaced by the new flow"


def test_a_patch_to_an_older_line_imports_as_a_patch_even_when_newer_versions_exist(store):
    from voice_agent.lines import content_file

    for version in ("2.0.0", "3.1.0"):
        path = "v2/lead_qualification.yaml" if version == "2.0.0" else "v3/lead_qualification.yaml"
        data = yaml.safe_load(content_file(path).read_text(encoding="utf-8"))
        store.import_content({"lines": data["lines"], "faq": data["faq"], **({"flow": data["flow"]} if data.get("flow") else {})}, version)
    data = yaml.safe_load(content_file("v1/lead_qualification.yaml").read_text(encoding="utf-8"))
    meta = store.import_content({"lines": data["lines"], "faq": data["faq"]}, "1.0.1", note="fewer जी", author="platform-cc")
    assert meta["bump_reason"].startswith("patch") and meta["parent"] == "1.0.0" and meta["status"] == "draft"
    assert [v["version"] for v in store.versions()][:3] == ["3.1.0", "2.0.0", "1.0.1"]
    assert store.live()["version"] == "1.0.0"
    with pytest.raises(ss.Invalid, match="needs a"):  # (a wording-only step cannot hide an added line)
        grown = {"lines": [*data["lines"], {"id": "brand_new_line", "tone": "warm", "text": {"normal": ["ठीक है."]}}], "faq": data["faq"]}
        store.import_content(grown, "1.0.2")


def test_script_1_0_1_is_wording_only_over_1_0_0():
    from voice_agent.lines import content_file

    old = yaml.safe_load(content_path().read_text(encoding="utf-8"))
    new = yaml.safe_load(content_file("v1/lead_qualification.yaml").read_text(encoding="utf-8"))
    assert new["script_version"] == "1.0.1" and ss.required_bump(old, new)[0] == "patch"
    assert {e["id"] for e in old["lines"]} == {e["id"] for e in new["lines"]}
    assert new["languages"] == old["languages"]


# ---------------------------------------------------------------- the lifecycle: only a stable version may be made live

def draft_2(store):
    data = yaml.safe_load(content_path().read_text(encoding="utf-8"))
    store.import_content({"lines": data["lines"], "faq": data["faq"]}, "1.1.0", note="more")


def test_only_a_stable_version_can_be_made_live(store):
    draft_2(store)
    with pytest.raises(ss.NotStable, match="draft") as err:
        store.set_live("1.1.0")
    assert err.value.status == "draft" and store.live()["version"] == "1.0.0"
    store.mark("1.1.0", "candidate", note="checks passed", by="checks")
    with pytest.raises(ss.NotStable, match="candidate"):
        store.set_live("1.1.0")
    promote_note = store.mark("1.1.0", "stable", note="Ashwin tested ten calls", by="Ashwin")
    assert promote_note["status"] == "stable" and promote_note["can_make_live"] is True
    assert store.set_live("1.1.0")["is_live"] is True and store.live()["version"] == "1.1.0"


def test_stable_needs_candidate_first_and_candidate_needs_a_note(store):
    draft_2(store)
    with pytest.raises(ss.Invalid, match="candidate"):
        store.mark("1.1.0", "stable", note="Ashwin tested", by="Ashwin")  # draft -> stable is not a step
    with pytest.raises(ss.Invalid, match="note"):
        store.mark("1.1.0", "candidate", note="", by="checks")
    with pytest.raises(ss.Invalid, match="by"):
        store.mark("1.1.0", "candidate", note="checks passed", by="")
    with pytest.raises(ss.Invalid, match="cannot be set by hand"):
        store.mark("1.1.0", "draft", note="x", by="Ashwin")


def test_a_draft_does_not_become_a_candidate_by_being_used_for_a_call(store, tmp_path):
    draft_2(store)
    live = ss.LiveScript(store, ss.baseline_texts(content_path(), "Pari"))
    live.library("v", tmp_path, "Pari", "1.1.0")  # a test call on the draft
    assert store.get("1.1.0")["status"] == "draft"


def test_the_versions_say_which_can_be_made_live(store):
    draft_2(store)
    rows = {v["version"]: v for v in store.versions()}
    assert rows["1.0.0"]["can_make_live"] is False  # (it is the live one)
    assert rows["1.1.0"]["can_make_live"] is False and store.view("1.1.0")["can_make_live"] is False
    stable(store, "1.1.0")
    assert store.view("1.1.0")["can_make_live"] is True


def test_a_newer_stable_going_live_deprecates_the_older_stable_ones_and_a_rollback_to_one_is_allowed(store):
    draft_2(store)
    stable(store, "1.1.0")
    assert store.get("1.0.0")["status"] == "stable"  # (marking is not going live: 1.0.0 stays stable while it is the live one)
    store.set_live("1.1.0")
    assert store.get("1.0.0")["status"] == "deprecated" and store.get("1.1.0")["status"] == "stable"
    store.set_live("1.0.0", rollback=True)  # a rollback to the version it replaced
    assert store.live()["version"] == "1.0.0"
    with pytest.raises(ss.NotStable):
        store.set_live("1.0.0")  # (a deprecated version is only reachable as a rollback)


# ---------------------------------------------------------------- live is per persona, also in the database (the unique index allows one live row per persona)

def test_a_second_personas_script_can_be_live_while_the_first_personas_stays_live(store):
    import yaml

    from voice_agent.lines import content_file

    pari = yaml.safe_load(content_file("v2/lead_qualification.yaml").read_text(encoding="utf-8"))
    store.import_content(pari, "2.0.0", note="pari v2")
    stable(store, "2.0.0")
    store.set_live("2.0.0")
    rohit = copy.deepcopy(pari)
    rohit["persona"] = "rohit"
    store.import_content(rohit, "3.0.0", note="rohit copy")
    stable(store, "3.0.0")
    store.set_live("3.0.0")  # (was: UniqueViolation script_versions_one_live in Postgres)
    assert store.live()["version"] == "2.0.0" and store.live("rohit")["version"] == "3.0.0"
    assert sorted(v["version"] for v in store.versions() if v["is_live"]) == ["2.0.0", "3.0.0"]
    stable_pari = store.import_content(copy.deepcopy(pari), "2.0.1", note="pari patch")
    stable(store, "2.0.1")
    store.set_live("2.0.1")  # a newer Pari script replaces only Pari's live one
    assert store.live()["version"] == "2.0.1" and store.live("rohit")["version"] == "3.0.0" and stable_pari["version"] == "2.0.1"


# ---------------------------------------------------------------- live is per persona AND family (TECH-77): the SOP script and our own script are live side by side

def test_the_sop_and_the_own_family_of_a_persona_are_live_side_by_side_and_replace_only_their_own(store):
    import yaml

    from voice_agent.lines import content_file

    own = yaml.safe_load(content_file("v2/lead_qualification.yaml").read_text(encoding="utf-8"))
    store.import_content(own, "2.0.0", note="our script")
    stable(store, "2.0.0")
    store.set_live("2.0.0")
    sop = copy.deepcopy(own)
    sop["family"] = "sop"
    store.import_content(sop, "3.0.0", note="sop script")
    stable(store, "3.0.0")
    store.set_live("3.0.0")  # (a second live row for the same persona: only the family differs)
    assert store.get("2.0.0")["status"] == "stable" and store.get("2.0.0")["is_live"] is True
    assert store.live()["version"] == "2.0.0" and store.live("pari", "sop")["version"] == "3.0.0" and store.live("pari", "own")["version"] == "2.0.0"
    assert store.live_scripts("pari") == [{"family": "own", "version": "2.0.0", "label": "Our script"}, {"family": "sop", "version": "3.0.0", "label": "SOP script"}]
    assert {v["version"]: v["family"] for v in store.versions() if v["version"] != "1.0.0"} == {"2.0.0": "own", "3.0.0": "sop"}
    store.import_content(copy.deepcopy(sop), "3.0.1", note="sop patch")
    stable(store, "3.0.1")
    store.set_live("3.0.1")  # a newer SOP script replaces and deprecates only the SOP one
    assert store.get("3.0.0")["status"] == "deprecated" and store.get("2.0.0")["status"] == "stable"
    assert store.live("pari", "own")["version"] == "2.0.0" and store.live("pari", "sop")["version"] == "3.0.1"


def test_an_unknown_family_is_refused(store):
    import yaml

    from voice_agent.lines import content_file

    bad = yaml.safe_load(content_file("v2/lead_qualification.yaml").read_text(encoding="utf-8"))
    bad["family"] = "other"
    with pytest.raises(ss.Invalid):
        store.import_content(bad, "2.0.0", note="x")
