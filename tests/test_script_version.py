"""Script versions: the yaml's version + content hash, stamped on every call, per-version metrics, and the show/diff CLI."""
import json
import subprocess
from pathlib import Path

import pytest
import yaml

from voice_agent import script_version as sv
from voice_agent.flow.record import CallRecord, Outcome, Turn
from voice_agent.learning import analyze_call_sync, by_version
from voice_agent.lines import LineLibrary, assets_dir, content_path
from voice_agent.objections import ObjectionLibrary
from voice_agent.textsim import TextCall, load_lines


def test_the_yaml_declares_a_semver_and_a_changelog():
    data = yaml.safe_load(content_path().read_text(encoding="utf-8"))
    assert data["script_version"] == "1.0.0"
    assert isinstance(data["changelog"], list) and data["changelog"][0]["version"] == "1.0.0"


def test_the_hash_follows_the_line_texts_and_flow_config_not_the_version_or_changelog(tmp_path):
    data = yaml.safe_load(content_path().read_text(encoding="utf-8"))
    base = sv.script_info(data)
    assert base["version"] == "1.0.0" and len(base["hash"]) == 12
    assert sv.script_info({**data, "script_version": "1.0.1", "changelog": []})["hash"] == base["hash"]
    data["lines"][0]["text"]["normal"][0] += " जी"
    assert sv.script_info(data)["hash"] != base["hash"]


def test_a_flow_config_change_changes_the_hash(monkeypatch):
    data = yaml.safe_load(content_path().read_text(encoding="utf-8"))
    before = sv.script_info(data)["hash"]
    monkeypatch.setattr("voice_agent.flow.controller.MAX_CLOSE_QUESTIONS", 5)
    assert sv.script_info(data)["hash"] != before


def test_the_library_carries_its_script_info():
    lines = load_lines()
    assert lines.script["version"] == "1.0.0" and len(lines.script["hash"]) == 12


async def test_every_call_record_is_stamped_with_the_script_and_the_banks(tmp_path):
    from voice_agent.lines import content_file

    bank = ObjectionLibrary(tmp_path, questions_seed_path=content_file("questions.yaml"))

    async def interpret(text, record):
        raise AssertionError

    call = TextCall("Pankaj", load_lines(), interpret, objections=bank)
    call.start()
    s = call.record.script
    assert s["version"] == "1.0.0" and s["hash"] == load_lines().script["hash"]
    assert len(s["questions_hash"]) == 12 and len(s["objections_hash"]) == 12
    again = CallRecord.from_dict(call.record.to_dict())
    assert again.script == s


def test_the_bank_hashes_change_when_an_approved_entry_changes(tmp_path):
    bank = ObjectionLibrary(tmp_path)
    before = bank.bank_hashes()
    bank.add("price", "example", "bahut mehenga hai kya yeh")
    after = bank.bank_hashes()
    assert after["objections"] != before["objections"] and after["questions"] == before["questions"]


def call(version, outcome, sub, turns, started=0.0, ended=60.0):
    rec = CallRecord(call_id=f"{version}-{sub}-{len(turns)}", lead_name="X", started_at=started, ended_at=ended,
                     script={"version": version, "hash": "h" * 12})
    rec.outcome, rec.sub_outcome = outcome, sub
    rec.turns = turns
    return rec


def bot(line_id):
    return Turn("bot", line_id, 0.0, line_id=line_id)


def cust(intent):
    return Turn("customer", "x", 0.0, intent=intent)


def test_metrics_are_stored_per_call_in_runs_and_summed_per_version(tmp_path):
    books = [call("1.0.0", Outcome.QUALIFIED, "Meeting Scheduled", [bot("ask_bill"), cust("question"), bot("question_noted"), cust("repeat")]),
             call("1.0.0", Outcome.NOT_QUALIFIED, "Not Interested", [bot("ask_bill"), cust("complaint"), bot("ask_bill")], ended=20.0),
             call("2.0.0", Outcome.CALLBACK, "Call Back - Interested", [bot("ask_bill"), cust("answer")], ended=30.0)]
    library = ObjectionLibrary(tmp_path / "lib")
    for rec in books:
        analyze_call_sync(rec, library, None, data_dir=tmp_path)
    report = by_version(tmp_path)
    v1, v2 = report["1.0.0"], report["2.0.0"]
    assert v1["calls"] == 2 and v1["outcomes"] == {"meeting": 1, "not_interested": 1}
    assert v1["avg_questions"] == 0.5 and v1["repeated_asks"] == 1 and v1["faq_misses"] == 1
    assert v1["avg_call_s"] == 40.0 and v1["annoyed_or_repeat"] == 2
    assert v2["outcomes"] == {"callback": 1} and v2["avg_call_s"] == 30.0


def test_analysing_a_call_again_replaces_it_in_the_report(tmp_path):
    rec = call("1.0.0", Outcome.QUALIFIED, "Meeting Scheduled", [bot("ask_bill")])
    library = ObjectionLibrary(tmp_path / "lib")
    analyze_call_sync(rec, library, None, data_dir=tmp_path)
    analyze_call_sync(rec, library, None, data_dir=tmp_path)
    assert by_version(tmp_path)["1.0.0"]["calls"] == 1


def test_calls_without_a_stamp_are_grouped_as_unversioned(tmp_path):
    rec = CallRecord(call_id="old", lead_name="X", started_at=0.0)
    analyze_call_sync(rec, ObjectionLibrary(tmp_path / "lib"), None, data_dir=tmp_path)
    assert "unversioned" in by_version(tmp_path)


def git_repo(tmp_path):
    def git(*a):
        subprocess.run(["git", *a], cwd=tmp_path, check=True, capture_output=True)

    git("init", "-q")
    git("config", "user.email", "t@t")
    git("config", "user.name", "t")
    (tmp_path / "content").mkdir()
    path = tmp_path / "content" / "lead_qualification.yaml"
    path.write_text(yaml.safe_dump({"script_version": "1.0.0", "lines": [
        {"id": "a", "text": {"normal": ["एक"]}}, {"id": "b", "text": {"normal": ["दो"]}}]}, allow_unicode=True))
    git("add", "."); git("commit", "-qm", "v1"); git("tag", "v1")
    path.write_text(yaml.safe_dump({"script_version": "1.1.0", "lines": [
        {"id": "a", "text": {"normal": ["एक जी"]}}, {"id": "c", "text": {"normal": ["तीन"]}}]}, allow_unicode=True))
    git("add", "."); git("commit", "-qm", "v2"); git("tag", "v2")
    return tmp_path


def test_diff_lists_added_removed_and_changed_lines_between_two_revisions(tmp_path):
    repo = git_repo(tmp_path)
    out = sv.diff("v1", "v2", repo=repo)
    assert "v1 (1.0.0) -> v2 (1.1.0)" in out
    assert "+ c" in out and "- b" in out and "~ a" in out and "एक जी" in out


def test_the_cli_shows_the_current_version(capsys):
    assert sv.main(["show"]) == 0
    out = capsys.readouterr().out
    assert "1.0.0" in out and sv.script_info(yaml.safe_load(content_path().read_text(encoding="utf-8")))["hash"] in out


def test_the_cli_prints_the_per_version_report(tmp_path, capsys):
    analyze_call_sync(call("1.0.0", Outcome.QUALIFIED, "Meeting Scheduled", [bot("ask_bill")]), ObjectionLibrary(tmp_path / "lib"), None, data_dir=tmp_path)
    assert sv.main(["report", "--data-dir", str(tmp_path)]) == 0
    assert "1.0.0" in capsys.readouterr().out
