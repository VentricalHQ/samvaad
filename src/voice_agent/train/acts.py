"""The map from the agent acts Track D labelled in human calls to the approved reply lines of our script, for the reply chooser, per script version.

An act is what the agent did ("rebuttal:price", "ask_bill", "echo_ack", "answer_question:visit_free"). Each act maps to the approved lines that do
it in a script major version (1: content/lead_qualification.yaml, 2: content/v2/lead_qualification.yaml). A line in no row (small talk, "other",
filler, holds, errors) is not a choice the chooser ranks. Nothing here writes text: a chooser can only ever hand back an id from this table AND
from the candidate list the controller gives it.

Ids are exact line ids; "faq:<topic>" is the answer to a Q&A bank topic; "@return" (script 2) stands for "the pending ask_* line said in mood=return":
a candidate may be written "ask_meter@return", which is that line in that mood, ranked as the act return_to_thread, not as a new ask.
REVIEW THIS TABLE: a wrong row teaches the chooser the wrong thing.
"""
from collections import defaultdict
from functools import lru_cache
from pathlib import Path

import yaml

from voice_agent.lines import content_path

OBJECTION_TYPES = ["price", "monsoon", "maintenance", "roof_safety", "think_later", "ask_family", "competitor", "trust", "not_interested"]
SCRIPT_FILES = {1: "lead_qualification.yaml", 2: "v2/lead_qualification.yaml", 5: "v5/lead_qualification.yaml"}
QUESTION_FILES = {1: "questions.yaml", 2: "v2/questions.yaml", 5: "v5/questions.yaml"}

_COMMON: dict[str, list[str]] = {
    "greet": ["greet_identity"],
    "identity_check": ["greet_identity", "identity_again", "ask_who_speaking"],
    "self_intro": ["intro"],  # not recording_note: it was removed from the opening
    "permission": ["ask_permission"],
    "pitch_other": ["pitch_short"],
    "pitch_finance": ["pitch_short", "ask_finance"],
    "ask_bill": ["ask_bill", "ask_bill_over_1500"],
    "ask_meter": ["ask_meter", "ask_name_match"],
    "ask_roof": ["ask_roof_type", "ask_roof_pipe", "ask_roof_combo"],
    "ask_area": ["ask_roof_area"],
    "ask_property": ["ask_property"],
    "ask_location": ["ask_location", "ask_discom", "ask_discom_city"],
    "ask_timeline": ["ask_timeline"],
    "ask_name": ["ask_house_name"],
    "ask_noc": ["ask_noc"],
    "echo_ack": ["ack_1", "ack_2", "ack_3", "ack_4", "ack_5", "ack_6", "ack_7", "ack_8", "ack_short_1", "ack_short_2", "ack_short_3", "ack_bill", "ack_city"],
    "slot_confirm": ["close_confirm_pref", "close_recap_day", "close_recap_1", "close_recap_2", "close_recap_3"],
    "callback_set": ["ask_callback_time", "ask_callback_clarify", "callback_confirm", "callback_close"],
    "close": ["goodbye", "any_more_questions", "any_questions"],  # the labels have no separate "ask any questions" act
}
ACT_LINES: dict[int, dict[str, list[str]]] = {
    1: {**_COMMON,
        "enquiry_hook": ["intro", "ask_open"],  # intro ends with a time check
        "pitch_visit": ["pitch_short"],  # in script 1 the pitch is the visit pitch
        "pitch_expert": ["pitch_short"],
        "pitch_subsidy": ["pitch_short"],
        "slot_offer": ["close_offer", "close_offer_day", "offer_slots_day", "ask_preferred_day"],
        "return_to_thread": ["ask_pending_prefix", "reask_prefix"]},
    2: {**_COMMON,
        "enquiry_hook": ["intro"],
        "identity_check": _COMMON["identity_check"] + ["enquiry_check"],
        "permission": _COMMON["permission"] + ["ask_continue_ok"],
        "pitch_visit": ["pitch_visit"],
        "pitch_expert": ["close_offer"],  # the expert piece lives in the visit offer
        "pitch_subsidy": ["ask_meter"],  # the normal variant gives the subsidy reason
        "slot_offer": ["close_offer", "close_offer_day", "ask_preferred_day"],
        "return_to_thread": ["@return"],
        "ask_timeline": ["ask_timeline", "ask_timeline_finance"],
        "echo_ack": _COMMON["echo_ack"] + ["ack_roof"],
        "callback_set": _COMMON["callback_set"] + ["callback_offer_time"],
        "close": _COMMON["close"] + ["close_whatsapp", "enquiry_denied_close"]},
}
# 5 (script 5.0.0, the owner/tenant branch and the invitation to ask): script 2's rows plus the lines 5.0.0 added. REVIEW: no human-labelled act exists for
# the owner lines, so each goes to the act it does closest to (asking for permission is the NOC question, the owner's name and phone are details of the house)
ACT_LINES[5] = {act: list(ids) for act, ids in ACT_LINES[2].items()}
ACT_LINES[5]["close"] += ["invite_question", "owner_referral_close"]  # "जी, पूछिए" after a bare yes to "any more questions?"; the owner referral ends the call
ACT_LINES[5]["ask_noc"] += ["ask_owner_permission", "ask_can_get_permission"]
ACT_LINES[5]["ask_name"] += ["ask_owner_name", "ask_owner_phone"]
ACT_LINES[5]["echo_ack"] += ["ack_negative", "confirm_no_permission", "confirm_owner_phone"]
for _version in ACT_LINES:  # rebuttal:<type>: the rebuttal line, and the reassurance when there is one
    for _t in OBJECTION_TYPES:
        ACT_LINES[_version][f"rebuttal:{_t}"] = [f"rebuttal_{_t}"] + ([f"reassure_{_t}"] if _t in ("price", "monsoon", "maintenance", "roof_safety", "trust") else [])
for _version in (2, 5):
    ACT_LINES[_version]["rebuttal:think_later"] = ACT_LINES[_version]["rebuttal:think_later"] + ["rebuttal_hook_later"]  # (coordinator's mapping for the v2 hook ids)


def _content_file(files: dict[int, str], version: int) -> Path:
    """The script file of that major; a major whose content is not in this checkout (script 5 before it is merged) reads script 2's, which it extends."""
    path = Path(content_path()).parent / files[version]
    return path if path.is_file() else Path(content_path()).parent / files[2]


def script_path(version: int = 1) -> Path:
    return _content_file(SCRIPT_FILES, version)


@lru_cache(maxsize=None)
def script_ids(version: int = 1) -> set[str]:
    return {line["id"] for line in yaml.safe_load(script_path(version).read_text(encoding="utf-8"))["lines"]}


@lru_cache(maxsize=None)
def faq_topics(version: int = 1) -> tuple[str, ...]:
    return tuple(e["id"] for e in yaml.safe_load(_content_file(QUESTION_FILES, version).read_text(encoding="utf-8")))


def act_lines(act: str, version: int = 1) -> list[str]:
    """The approved line ids that do this act in this script version; answer_question:<topic> is the Q&A bank's faq:<topic>."""
    if act.startswith("answer_question:"):
        topic = act.split(":", 1)[1]
        return [f"faq:{topic}"] if topic in faq_topics(version) else []
    return list(ACT_LINES[version].get(act, []))


@lru_cache(maxsize=None)
def line_acts(version: int = 1) -> dict[str, list[str]]:
    """The inverse: line id -> the acts it can be (a line may be in several). In script 2, "<ask line>@return" is return_to_thread."""
    out: dict[str, list[str]] = defaultdict(list)
    for act, ids in ACT_LINES[version].items():
        for line_id in ids:
            out[line_id].append(act)
    for topic in faq_topics(version):
        out[f"faq:{topic}"].append(f"answer_question:{topic}")
    if version >= 2:
        for line in yaml.safe_load(script_path(version).read_text(encoding="utf-8"))["lines"]:
            if line["id"].startswith("ask_") and "return" in (line.get("text") or {}):
                out[f"{line['id']}@return"].append("return_to_thread")
    return dict(out)


def mapped_acts(version: int = 1) -> list[str]:
    return sorted(ACT_LINES[version]) + [f"answer_question:{t}" for t in faq_topics(version)]
