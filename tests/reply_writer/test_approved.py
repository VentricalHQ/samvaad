import json
from pathlib import Path

import pytest
import yaml

from voice_agent.nlu.responder import load_fact_sheet
from voice_agent.reply_writer.approved import ApprovedPool, similarity
from voice_agent.reply_writer.eval_moments import turns_of
from voice_agent.reply_writer.prompt import FINAL_LINE, RETRIEVED_HEAD, build_prompt

PARI = {"name": "Pari", "company": "SolarSquare", "gender": "female", "style": []}
CTX = [{"role": "agent", "text": "बिल कितना आता है?"}, {"role": "customer", "text": "बहुत महँगा है यार"}]
LIB = [("price", "समझ सकती हूँ। EMI के options हैं।", None), ("price", "जी बिल्कुल, visit में expert बता देंगे।", None), ("price", "यह सिर्फ़ rohit का है", "rohit"),
       ("trust", "आपका सवाल बिल्कुल सही है।", "pari")]


def test_the_block_is_inserted_right_before_the_final_line_exactly_as_in_training():
    plain = build_prompt(PARI, "price", CTX, fact_sheet=load_fact_sheet(), with_rules=False)
    rag = build_prompt(PARI, "price", CTX, fact_sheet=load_fact_sheet(), with_rules=False, retrieved=["एक", "दो"])
    assert plain.system.endswith("\n\n" + FINAL_LINE)
    assert rag.system == plain.system[: -len(FINAL_LINE)] + RETRIEVED_HEAD + "\n- एक\n- दो\n\n" + FINAL_LINE and rag.user == plain.user
    assert build_prompt(PARI, "price", CTX, fact_sheet=load_fact_sheet(), with_rules=False, retrieved=[]).system == plain.system  # nothing found: no block


def test_the_two_nearest_approved_replies_in_the_personas_gender_by_jaccard_then_position():
    pool = ApprovedPool(LIB)
    got = pool.retrieve("price", "समझ सकती हूँ EMI के options", "male")
    assert got[0] == "समझ सकता हूँ। EMI के options हैं।" and len(got) == 2  # closest first, in the male grammar
    assert all("rohit" not in g for g in pool.retrieve("price", "x", "female", persona="pari"))  # another persona's row is not Pari's
    assert any("rohit" in g for g in pool.retrieve("price", "यह सिर्फ़ rohit का है", "male", persona="rohit"))
    assert ApprovedPool([("price", "क", None), ("price", "ख", None), ("price", "ग", None)]).retrieve("price", "कुछ और", "female") == ["क", "ख"]  # a tie: the lower position first
    assert pool.retrieve("annoyance", "x", "female") == [] and pool.retrieve(None, "x", "female") == []


def test_with_no_library_rows_the_satisfied_concern_replies_that_pass_the_checks_are_used():
    pool = ApprovedPool([], [("visit_free", "visit free है क्या", "जी, दोनों visits free हैं और कोई commitment नहीं।"), ("visit_free", "x", "आपका slot confirmed है, सिर्फ़ ₹500 लगेंगे।")])
    assert pool.retrieve("visit_free", "visit free है क्या", "female") == ["जी, दोनों visits free हैं और कोई commitment नहीं।"]  # the one with a figure and "confirmed" is dropped


def test_ashwins_dnc_rows_answer_wrong_number_and_other_goes_to_off_topic():
    pool = ApprovedPool([("dnc", "माफ़ कीजिए, मैं नंबर हटवा देती हूँ।", None), ("off_topic", "जी, उस बारे में मुझे नहीं पता।", None)])
    assert pool.retrieve("wrong_person", "गलत नंबर है", "female") == ["माफ़ कीजिए, मैं नंबर हटवा देती हूँ।"]
    assert pool.retrieve("other", "cricket कौन जीता", "female") == ["जी, उस बारे में मुझे नहीं पता।"]


def test_the_shared_pool_is_refreshed_after_its_ttl_and_an_unreadable_database_gives_an_empty_pool(monkeypatch):
    ApprovedPool._shared = None
    calls = []
    monkeypatch.setattr("voice_agent.reply_writer.approved.POOL_TTL_S", 0.0)
    assert ApprovedPool.shared(lambda: calls.append(1) or ApprovedPool(LIB)).retrieve("trust", "x", "female")
    ApprovedPool.shared(lambda: calls.append(1) or ApprovedPool(LIB))
    assert len(calls) == 2  # new rows approved a minute ago are picked up
    ApprovedPool._shared = None

    def broken():
        raise RuntimeError("no database")

    assert ApprovedPool.shared(broken).retrieve("price", "x", "female") == []
    ApprovedPool._shared = None


ROWS4 = Path("/Users/ashwinpandey/sse/platform/samvad-writer/data/rows4/rows_test.jsonl")


@pytest.mark.skipif(not ROWS4.is_file(), reason="platform-cc's 0.3.0 evaluation rows are not on this machine")
def test_the_prompt_equals_platform_ccs_0_3_0_rows_byte_for_byte():
    rows = [json.loads(l) for l in open(ROWS4, encoding="utf-8") if l.strip()][:150]
    facts, checked = yaml.safe_load((Path(__file__).parents[1] / "fixtures/fact_sheet_030.yaml").read_text(encoding="utf-8")), 0  # the fact sheet those rows were rendered with
    for r in rows:
        system = r["messages"][0]["content"]
        gender = "male" if "a man." in system else "female"
        name = "Rohit" if gender == "male" else "Pari"
        retrieved = []
        if RETRIEVED_HEAD in system:
            block = system.split(RETRIEVED_HEAD + "\n", 1)[1].split("\n\n" + FINAL_LINE, 1)[0]
            retrieved = [l[2:] for l in block.split("\n")]
        p = build_prompt({"name": name, "company": "SolarSquare", "gender": gender, "style": []}, r["label"], turns_of(r), fact_sheet=facts, gender=gender, with_rules=False, retrieved=retrieved)
        assert [m["content"] for m in p.messages] == [m["content"] for m in r["messages"][:2]], r["id"]
        checked += 1
    assert checked >= 100


def test_replies_that_state_a_subsidy_amount_or_timing_never_reach_the_live_pool():
    from voice_agent.reply_writer.approved import ApprovedPool, states_subsidy_figure

    bad = ["subsidy 78,000 रुपये तक मिलती है", "सब्सिडी 1,08,000 तक की होती है", "सब्सिडी आने में 1 से डेढ़ महीने लगते हैं", "सब्सिडी दो लाख की है", "subsidy जनवरी 2027 में खत्म हो रही है", "सब्सिडी कुछ हफ्ते में आ जाती है"]
    good = ["subsidy के कागज़ी process में SolarSquare मदद करती है", "सब्सिडी की amount और timing expert visit पर बताएँगे", "बिल कम होता है और EMI के options हैं", "installation में 2 दिन लगते हैं"]  # (a figure is fine when the subsidy is not talked about)
    assert all(states_subsidy_figure(t) for t in bad) and not any(states_subsidy_figure(t) for t in good)
    pool = ApprovedPool([("price", t, None) for t in bad + good], concern=[("price", "बहुत महँगा है", t) for t in bad + good])
    shown = pool.library["price"]
    assert [t for t, _ in shown] == good  # the library rows with a subsidy figure are dropped
    assert not any(states_subsidy_figure(t) for t in pool.concern["price"])  # and so are the satisfied concern replies
    assert not any(states_subsidy_figure(t) for t in pool.retrieve("price", "सब्सिडी कितनी मिलेगी", "female"))


def test_check_reply_refuses_a_figure_free_subsidy_timing_too():
    from voice_agent.reply_writer.checks import check_reply

    for text in ("सब्सिडी जनवरी में खत्म हो रही है, visit पर बात करेंगे", "सब्सिडी की स्कीम खत्म हो रही है, जल्दी कीजिए", "subsidy कुछ हफ्ते में आ जाती है, visit पर देखेंगे"):
        assert "subsidy:amount_or_timing" in check_reply(text, "female", "सब्सिडी कब तक मिलेगी?", label="price"), text
    assert "subsidy:amount_or_timing" not in check_reply("सब्सिडी की amount और timing expert visit पर बताएँगे", "female", "सब्सिडी कब तक मिलेगी?", label="price")


def test_check_reply_refuses_a_written_reply_with_a_subsidy_amount_or_timing():
    from voice_agent.reply_writer.checks import check_reply

    for text in ("जी, subsidy ₹78000 तक मिलती है, visit पर देखेंगे", "सब्सिडी 1 जनवरी 2027 तक चल रही है, visit पर देखेंगे", "subsidy आने में 1 से डेढ़ महीने लगते हैं, visit पर बताएँगे"):
        assert "subsidy:amount_or_timing" in check_reply(text, "female", "सब्सिडी कितनी मिलेगी?", label="price") or any(p.startswith("facts:") for p in check_reply(text, "female", "सब्सिडी कितनी मिलेगी?", label="price")), text
