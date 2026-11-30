from pathlib import Path
from types import SimpleNamespace
import pytest
import yaml

from voice_agent.train import acts


@pytest.mark.parametrize("version", [1, 2])
def test_every_mapped_line_is_an_approved_line_of_that_script_version(version):
    approved = acts.script_ids(version)
    missing = {(act, i) for act, ids in acts.ACT_LINES[version].items() for i in ids if i not in approved and not i.startswith("@")}
    assert not missing, f"script {version}: not approved lines: {sorted(missing)}"


@pytest.mark.parametrize("version", [1, 2])
def test_answer_question_acts_map_to_that_versions_qa_bank(version):
    assert "visit_free" in acts.faq_topics(version) and acts.act_lines("answer_question:visit_free", version) == ["faq:visit_free"]
    assert acts.act_lines("answer_question:no_such_topic", version) == [] and acts.act_lines("small_talk", version) == []
    assert acts.act_lines("rebuttal:price", version) == ["rebuttal_price", "reassure_price"]


def test_review_fixes_and_the_differences_between_script_versions():
    one, two = acts.ACT_LINES[1], acts.ACT_LINES[2]
    assert one["self_intro"] == two["self_intro"] == ["intro"]  # recording_note is gone
    assert one["pitch_visit"] == ["pitch_short"] and two["pitch_visit"] == ["pitch_visit"]
    assert "pitch_short" not in one["slot_offer"] and "close_offer" in one["slot_offer"]
    assert two["pitch_expert"] == ["close_offer"] and two["pitch_subsidy"] == ["ask_meter"]
    assert one["enquiry_hook"] == ["intro", "ask_open"] and two["enquiry_hook"] == ["intro"]
    assert one["return_to_thread"] == ["ask_pending_prefix", "reask_prefix"] and two["return_to_thread"] == ["@return"]
    assert "close_whatsapp" in two["close"] and "close_whatsapp" not in one["close"]


def test_the_inverse_gives_each_line_its_acts_and_script_2_has_return_moods():
    one, two = acts.line_acts(1), acts.line_acts(2)
    assert one["rebuttal_trust"] == ["rebuttal:trust"] and "echo_ack" in one["ack_1"] and one["faq:visit_free"] == ["answer_question:visit_free"]
    assert set(one["pitch_short"]) == {"pitch_visit", "pitch_other", "pitch_expert", "pitch_subsidy", "pitch_finance"}
    assert two["ask_meter@return"] == ["return_to_thread"] and two["ask_meter"] == ["ask_meter", "pitch_subsidy"]
    assert "ask_meter@return" not in one and "pitch_visit" in two and two["pitch_visit"] == ["pitch_visit"]


def test_the_four_v2_hook_ids_are_mapped():
    two = acts.ACT_LINES[2]
    assert "enquiry_check" in two["identity_check"] and "ask_continue_ok" in two["permission"]
    assert "rebuttal_hook_later" in two["rebuttal:think_later"] and "enquiry_denied_close" in two["close"]
    assert "rebuttal_hook_later" not in acts.ACT_LINES[1]["rebuttal:think_later"]


# ---- script 5 (major 5 uses its own table: script 2's plus the lines 5.0.0 added) -------------------------------------------------------

V5 = Path(__file__).resolve().parents[3] / "voice-agent-script" / "content" / "v5" / "lead_qualification.yaml"


def test_script_5_has_script_2s_rows_plus_the_new_lines():
    five = acts.ACT_LINES[5]
    for act, ids in acts.ACT_LINES[2].items():
        assert set(ids) <= set(five[act])  # nothing script 2 knew is lost
    assert "invite_question" in five["close"] and "any_more_questions" in five["close"]  # the invitation after a bare yes is the close's question
    assert {"ask_owner_permission", "ask_can_get_permission"} <= set(five["ask_noc"])
    assert {"ask_owner_name", "ask_owner_phone"} <= set(five["ask_name"])
    assert "owner_referral_close" in five["close"] and {"ack_negative", "confirm_no_permission", "confirm_owner_phone"} <= set(five["echo_ack"])
    assert "pitch_visit" in five["pitch_visit"]
    inverse = acts.line_acts(5)
    assert inverse["invite_question"] == ["close"] and "ask_owner_name" in inverse and "ask_meter@return" in inverse  # the @return lines still work in 5


def test_script_5_rows_name_real_line_ids_when_the_script_is_here():
    if not V5.is_file():
        pytest.skip("content/v5 is not in this checkout yet")
    approved = {line["id"] for line in yaml.safe_load(V5.read_text(encoding="utf-8"))["lines"]}
    missing = {(a, i) for a, ids in acts.ACT_LINES[5].items() for i in ids if i not in approved and not i.startswith("@")}
    assert not missing, missing


def test_the_chooser_picks_the_act_table_of_the_calls_script_major():
    from voice_agent.session import chooser_script_table

    assert chooser_script_table(SimpleNamespace(_major=5, _v2=True)) == 5
    assert chooser_script_table(SimpleNamespace(_major=3, _v2=True)) == 2  # no table of its own yet: script 2's
    assert chooser_script_table(SimpleNamespace(_major=2, _v2=True)) == 2 and chooser_script_table(SimpleNamespace(_major=1, _v2=False)) == 1
    assert chooser_script_table(SimpleNamespace()) == 1
