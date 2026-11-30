"""The controller's rules for rude and refusing customers (Track B's harsh sim): at most one soft rebuttal, no rebuttal or pitch after a clear no, a callback offered once and then
a polite goodbye, a wrong number said so. Offline, the scripted lines only (₹0)."""
import asyncio
from pathlib import Path

from voice_agent.sim import harsh
from voice_agent.sim.personas import load_personas

ROOT = Path(__file__).resolve().parents[2]


def test_every_harsh_persona_gets_a_calm_call_with_one_rebuttal_at_most_and_no_push_after_a_no():
    personas = load_personas(ROOT / "evals" / "sim_personas_harsh.yaml")
    grades = asyncio.run(harsh.run_many(personas, len(personas) * 3))  # three rounds (the customer's random choices differ)
    failed = [(g["persona"], g["problems"]) for g in grades if not g["pass"]]
    assert not failed, failed


def _v8_call(tmp_path):
    import copy

    import yaml

    from voice_agent.lines import LineLibrary, content_file
    from voice_agent.nlu import parsers
    from voice_agent.objections import ObjectionLibrary
    from voice_agent.textsim import TextCall, offline_interpret

    parsers.set_library_examples([], [])
    data = yaml.safe_load(content_file("v8/lead_qualification.yaml").read_text(encoding="utf-8"))
    return TextCall("Harish", LineLibrary.from_data(copy.deepcopy(data), "t", tmp_path), offline_interpret,
                    objections=ObjectionLibrary(tmp_path / "bank", questions_seed_path=content_file("v8/questions.yaml")))


def _ids(r):
    return [u.line_id for u in r.utterances if not u.line_id.startswith("ack_")]


def test_a_plain_no_at_the_enquiry_check_is_not_interested_not_a_wrong_number(tmp_path):
    async def run():
        call = _v8_call(tmp_path)
        call.start()
        await call.say("हाँ बोलिए")
        r = await call.say("नहीं")  # to "आप plan कर रहे हैं?"
        assert _ids(r) == ["enquiry_check"]
        r = await call.say("नहीं")
        assert _ids(r) == ["offer_callback_later"] and not r.end_call  # one callback offer (v8's gentler line)
        r = await call.say("नहीं, रखो")
        assert r.end_call and call.record.sub_outcome == "Not Interested"

    asyncio.run(run())


def test_a_wrong_number_claim_ends_politely_and_a_hang_up_after_it_gets_no_pitch(tmp_path):
    async def run():
        call = _v8_call(tmp_path)
        call.start()
        await call.say("कौन है ये, गलत नंबर है")
        await call.say("मैंने कोई सोलर के लिए नहीं पूछा")
        r = await call.say("रखो फोन")
        said = [t.line_id for t in call.record.turns if t.speaker == "bot"]
        assert r.end_call and call.record.outcome.value == "wrong_number" and not any(i.startswith(("pitch", "rebuttal", "close_offer")) for i in said)

    asyncio.run(run())
