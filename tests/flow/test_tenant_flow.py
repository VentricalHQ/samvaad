"""A customer on rent (flow flag tenant_flow, script 4): does the owner give permission? can they get it? if not, confirm the disqualification, then ask for the
owner's name and number (once each), read the number back, and make a referral lead. Operational data: masked in the transcript, kept in the fields."""
import copy

import pytest
import yaml

from voice_agent.flow.controller import FLOW_FLAGS, REQUIRED_LINES, flow_problems
from voice_agent.flow.record import Outcome
from voice_agent.leads import JsonLeads, after_call
from voice_agent.lines import LineLibrary, content_file
from voice_agent.nlu import parsers
from voice_agent.objections import ObjectionLibrary
from voice_agent.textsim import TextCall, offline_interpret

RENT = "Hum kiraaye pe rehte hain"


@pytest.fixture(autouse=True)
def _clean_parsers():
    parsers.set_library_examples([], [])
    yield
    parsers.set_library_examples([], [])


def library(tmp_path, **flow):
    data = yaml.safe_load(content_file("v4/lead_qualification.yaml").read_text(encoding="utf-8"))
    data["flow"] = {**data.get("flow", {}), "rent_check": False, "tenant_flow": True, **flow}
    return LineLibrary.from_data(copy.deepcopy(data), "t", tmp_path)


def make(tmp_path, **flow):
    bank = ObjectionLibrary(tmp_path / "bank")
    return TextCall("Ramesh", library(tmp_path, **flow), offline_interpret, objections=bank)


async def to_rent(call, rent=RENT):
    call.start()
    r = None
    for t in ("haan", "haan", "3000", "mere naam par", rent):
        r = await call.say(t)
    return r


def ids(r):
    return [u.line_id for u in r.utterances]


def said(call):
    return [t.line_id for t in call.record.turns if t.speaker == "bot"]


async def refused_twice(call):
    r = await to_rent(call)
    assert ids(r)[-1] == "ask_owner_permission"
    r = await call.say("nahi")
    assert ids(r)[-1] == "ask_can_get_permission"
    r = await call.say("nahi")
    assert ids(r)[-1] == "confirm_no_permission" and call.record.outcome is None
    r = await call.say("haan sahi hai")
    assert ids(r)[-1] == "ask_owner_name" and call.record.outcome is None
    return r


async def test_rent_words_ask_for_the_owners_permission(tmp_path):
    call = make(tmp_path)
    r = await to_rent(call)
    assert call.record.fields["property_rented"] is True and ids(r)[-1] == "ask_owner_permission"


async def test_1_the_owner_gave_permission_the_call_goes_on(tmp_path):
    call = make(tmp_path)
    await to_rent(call)
    r = await call.say("haan malik ne de di hai")
    f = call.record.fields
    assert f["noc_ok"] is True and "noc_to_obtain" not in f and call.record.outcome is None and not r.end_call
    assert "ask_can_get_permission" not in said(call)


async def test_2_not_yet_but_they_can_get_it_the_call_goes_on_to_the_booking_for_the_visit_team_to_confirm(tmp_path):
    call = make(tmp_path)
    await to_rent(call)
    r = await call.say("nahi abhi nahi hai")
    assert ids(r)[-1] == "ask_can_get_permission"
    r = await call.say("haan ho jayega, main puchh lunga")
    f = call.record.fields
    assert f["noc_ok"] is True and f["noc_to_obtain"] is True and "noc_to_obtain" in call.record.flags and call.record.outcome is None
    for text in ("lanter 400 sqft", "independent house", "pune 411038", "is mahine, emi chahiye"):
        r = await call.say(text)
    r = await call.say("shaam")
    assert call.record.sub_outcome == "Meeting Scheduled" and call.record.fields["noc_to_obtain"] is True


async def test_3_cannot_get_it_confirm_then_the_owners_name_and_number_are_asked_and_read_back_and_the_call_closes(tmp_path):
    call = make(tmp_path)
    await refused_twice(call)
    r = await call.say("Suresh Patil")
    assert ids(r)[-1] == "ask_owner_phone" and call.record.outcome is None
    r = await call.say("98765 43210")
    assert ids(r)[-1] == "confirm_owner_phone" and "नौ आठ सात छह पाँच" in r.utterances[0].text and "चार तीन दो एक शून्य" in r.utterances[0].text
    r = await call.say("haan sahi hai")
    f = call.record
    assert ids(r) == ["owner_referral_close"] and r.end_call
    assert f.outcome == Outcome.NOT_QUALIFIED and f.sub_outcome == "Non Qualified - No NOC / Roof Ownership Issue"
    assert f.fields["owner_name"] == "Suresh Patil" and f.fields["owner_phone"] == "9876543210" and f.fields["owner_referral"] is True


async def test_4_the_owners_details_are_masked_in_the_transcript_and_a_lead_is_made(tmp_path):
    call = make(tmp_path)
    await refused_twice(call)
    await call.say("Suresh Patil")
    await call.say("98765 43210")
    await call.say("haan sahi hai")
    texts = [t.text for t in call.record.turns if t.speaker == "customer"]
    assert "Suresh Patil" not in " ".join(texts) and "98765" not in " ".join(texts) and "43210" not in " ".join(texts)
    assert "[owner name]" in texts and "[owner phone]" in texts
    assert sum(t.sensitive for t in call.record.turns) >= 2
    lead = after_call(call.record, JsonLeads(tmp_path))
    assert lead["name"] == "Suresh Patil" and lead["phone"] == "9876543210" and lead["source"] == "owner_referral"
    assert lead["referred_by"] == "Ramesh" and lead["created_from_call"] == call.record.call_id
    assert lead["city"] == "" and lead["pincode"] == ""  # (this call ended before the location was asked: nothing to copy)
    bot_lines = " ".join(t.text for t in call.record.turns if t.speaker == "bot")
    assert "9876543210" not in bot_lines  # (the number is read back as spoken digits, never written)


async def test_5_a_tenant_who_gives_a_name_but_refuses_the_number_closes_politely_with_the_name_only(tmp_path):
    call = make(tmp_path)
    await refused_twice(call)
    await call.say("Suresh Patil")
    r = await call.say("number nahi dunga")
    assert r.end_call and ids(r) == ["owner_referral_close"] and "owner_phone" not in call.record.fields
    assert call.record.fields["owner_name"] == "Suresh Patil"
    assert after_call(call.record, JsonLeads(tmp_path))["phone"] == ""


async def test_6_a_tenant_who_refuses_both_closes_politely_and_no_lead_is_made(tmp_path):
    call = make(tmp_path)
    await refused_twice(call)
    r = await call.say("nahi bata sakta")
    assert ids(r)[-1] == "ask_owner_phone"  # (each is asked once)
    r = await call.say("nahi")
    assert r.end_call and ids(r)[-1] == "nq_close" and call.record.sub_outcome == "Non Qualified - No NOC / Roof Ownership Issue"
    assert "owner_name" not in call.record.fields and "owner_phone" not in call.record.fields
    assert after_call(call.record, JsonLeads(tmp_path)) is None
    assert said(call).count("ask_owner_name") == 1 and said(call).count("ask_owner_phone") == 1


async def test_7_a_number_that_is_not_ten_digits_is_asked_once_more_then_given_up(tmp_path):
    call = make(tmp_path)
    await refused_twice(call)
    await call.say("Suresh")
    r = await call.say("98765 432")
    assert ids(r)[-1] == "ask_owner_phone"  # (the same question once more)
    r = await call.say("pata nahi yaad nahi hai")
    assert r.end_call and "owner_phone" not in call.record.fields and call.record.fields["owner_name"] == "Suresh"
    assert said(call).count("ask_owner_phone") == 2


async def test_8_a_wrong_read_back_gets_one_more_try(tmp_path):
    call = make(tmp_path)
    await refused_twice(call)
    await call.say("Suresh")
    await call.say("98765 43210")
    r = await call.say("nahi galat hai")
    assert ids(r)[-1] == "ask_owner_phone"
    r = await call.say("91234 56780")
    assert ids(r)[-1] == "confirm_owner_phone" and "नौ एक दो तीन चार" in r.utterances[0].text and "पाँच छह सात आठ शून्य" in r.utterances[0].text
    r = await call.say("haan")
    assert r.end_call and call.record.fields["owner_phone"] == "9123456780"


async def test_9_the_confirmation_of_the_disqualification_can_be_corrected_and_the_call_goes_on(tmp_path):
    call = make(tmp_path)
    await to_rent(call)
    await call.say("nahi")
    await call.say("nahi")
    r = await call.say("nahi nahi, ho jayega malik se")
    assert call.record.outcome is None and not r.end_call and "owner_name" not in call.record.fields


async def test_10_a_number_given_with_the_name_is_taken_and_not_asked_again(tmp_path):
    call = make(tmp_path)
    await refused_twice(call)
    r = await call.say("Suresh Patil, 98765 43210")
    assert ids(r)[-1] == "confirm_owner_phone" and said(call).count("ask_owner_phone") == 0
    await call.say("haan")
    assert call.record.fields["owner_name"] == "Suresh Patil" and call.record.fields["owner_phone"] == "9876543210"


async def test_without_the_flag_nothing_of_this_happens(tmp_path):
    call = make(tmp_path, tenant_flow=False)
    r = await to_rent(call)
    assert "ask_owner_permission" not in said(call) and call.record.fields.get("property_rented") is None


def test_the_flag_is_known_and_asks_for_its_lines():
    assert "tenant_flow" in FLOW_FLAGS and {"ask_owner_permission", "ask_can_get_permission", "confirm_no_permission", "ask_owner_name", "ask_owner_phone",
                                           "confirm_owner_phone", "owner_referral_close"} == set(REQUIRED_LINES["tenant_flow"])
    assert flow_problems({"tenant_flow": True}) == [] and flow_problems({"tenant_flow": "yes"})


async def test_a_script_that_lacks_the_lines_runs_without_the_flow_not_with_a_crash(tmp_path):
    data = yaml.safe_load(content_file("v3/lead_qualification.yaml").read_text(encoding="utf-8"))
    data["flow"] = {**data["flow"], "tenant_flow": True}
    call = TextCall("Ramesh", LineLibrary.from_data(copy.deepcopy(data), "t", tmp_path), offline_interpret, objections=ObjectionLibrary(tmp_path / "b"))
    r = await to_rent(call)
    assert "tenant_flow" not in call.controller._flow and not r.end_call


def test_the_import_refuses_tenant_flow_without_its_lines():
    from voice_agent import script_store as ss
    from voice_agent.lines import content_path

    store = ss.ScriptStore(ss.MemoryRepo())
    store.seed(content_path())
    data = yaml.safe_load(content_file("v3/lead_qualification.yaml").read_text(encoding="utf-8"))
    with pytest.raises(ss.Invalid, match="ask_owner_permission"):
        store.import_content({"lines": data["lines"], "faq": data["faq"], "flow": {**data["flow"], "tenant_flow": True}}, "4.0.0")


async def test_the_session_makes_the_referral_lead_when_the_call_ends(tmp_path):
    from types import SimpleNamespace

    from voice_agent.session import CallSession

    call = make(tmp_path)
    await refused_twice(call)
    await call.say("Suresh Patil")
    await call.say("98765 43210")
    await call.say("haan sahi hai")
    stub = SimpleNamespace(settings=SimpleNamespace(data_dir=tmp_path))
    CallSession._make_leads(stub, call.record)
    leads = JsonLeads(tmp_path).list()
    assert len(leads) == 1 and leads[0]["name"] == "Suresh Patil" and leads[0]["phone"] == "9876543210"
    plain = make(tmp_path / "plain")
    await to_rent(plain)
    CallSession._make_leads(stub, plain.record)  # a call with no owner details makes none
    assert len(JsonLeads(tmp_path).list()) == 1


def test_the_import_command_refuses_a_superseded_script_and_a_file_whose_version_is_not_the_one_asked(monkeypatch, tmp_path, capsys):
    from voice_agent import script_store as ss

    monkeypatch.setenv("DATABASE_URL", "postgresql://unused")
    monkeypatch.setattr(ss, "open_store", lambda *a, **k: ss.ScriptStore(ss.MemoryRepo()))
    with pytest.raises(SystemExit, match="superseded by 4.0.0"):
        ss.main(["import", str(content_file("v3/lead_qualification.yaml")), "--version", "3.1.0"])
    with pytest.raises(SystemExit, match="script_version"):
        ss.main(["import", str(content_file("v4/lead_qualification.yaml")), "--version", "4.0.1"])


def test_script_4_imports_as_a_major_with_the_tenant_flow_and_the_replay_flags():
    from voice_agent import script_store as ss
    from voice_agent.lines import content_path

    store = ss.ScriptStore(ss.MemoryRepo())
    store.seed(content_path())
    data = yaml.safe_load(content_file("v4/lead_qualification.yaml").read_text(encoding="utf-8"))
    meta = store.import_content({"lines": data["lines"], "faq": data["faq"], "flow": data["flow"]}, "4.0.0", note="script 4", author="platform-cc")
    assert meta["bump_reason"].startswith("major") and meta["status"] == "draft" and meta["is_live"] is False
    flow = store.get("4.0.0")["content"]["flow"]
    assert flow["tenant_flow"] is True and flow["bank_two_words"] is True and "rent_check" not in flow
