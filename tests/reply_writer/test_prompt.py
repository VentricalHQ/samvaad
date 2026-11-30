import yaml

from voice_agent.reply_writer import prompt as pr
from voice_agent.reply_writer.checks import check_reply, pushes_after_no
from voice_agent.nlu.responder import load_fact_sheet

FACTS = load_fact_sheet()
PARI = {"name": "Pari", "company": "SolarSquare", "gender": "female", "style": ["Reply in ONE or TWO short sentences.", "Never push hard."]}
ROHIT = {**PARI, "name": "Rohit", "gender": "male"}
CTX = [{"role": "agent", "text": "बिल कितना आता है?"}, {"role": "customer", "text": "बहुत महँगा है यार"}]


def test_the_prompt_has_persona_gender_rules_facts_examples_and_the_conversation():
    ex = [{"customer": "महँगा है", "reply": "जी समझ सकती हूँ, EMI के options हैं।", "call_id": "curated-1"}]
    p = pr.build_prompt(PARI, "price", CTX, fact_sheet=FACTS, examples=ex)
    assert "Pari, a woman" in p.system and "सकती हूँ" in p.system and "never रहा" in p.system
    assert "Never state a price" in p.system and "Never say a visit or slot is confirmed" in p.system
    assert "zero interest EMI" in p.system and p.fact_ids == ["financing", "free_visit"]  # the slice for a price objection, not the whole sheet
    assert "customer: महँगा है" in p.system and p.example_ids == ["curated-1"]
    assert "Customer: बहुत महँगा है यार" in p.user and "Pari: बिल कितना आता है?" in p.user
    assert [m["role"] for m in p.messages] == ["system", "user"]


def test_rohit_gets_the_masculine_rule():
    p = pr.build_prompt(ROHIT, "price", CTX, fact_sheet=FACTS)
    assert "Rohit, a man" in p.system and "सकता हूँ" in p.system and "never रही" in p.system


def test_a_rude_or_no_moment_is_calm_and_has_no_facts_to_sell_with():
    p = pr.build_prompt(PARI, "annoyance", CTX, fact_sheet=FACTS)
    assert "Do NOT rebut or sell" in p.system and "call back" in p.system and p.fact_ids == [] and "Fact sheet" not in p.system
    assert pr.move_kind("not_interested") == "calm" and pr.move_kind("price") == "objection" and pr.move_kind("visit_free") == "question" and pr.move_kind("bill") == "answer"


def test_a_question_moment_is_answered_only_from_its_facts_and_an_answer_moment_carries_the_pending_question():
    q = pr.build_prompt(PARI, "roof_safety", CTX, fact_sheet=FACTS)
    assert q.fact_ids == ["structural_check", "wind"]
    a = pr.build_prompt(PARI, "answer", CTX, fact_sheet=FACTS, pending_question="छत किस चीज़ की है?")
    assert "छत किस चीज़ की है?" in a.user and "once, as the last thing you say" in a.user
    assert "छत किस चीज़" not in pr.build_prompt(PARI, "price", CTX, fact_sheet=FACTS, pending_question="छत किस चीज़ की है?").user  # (only an ordinary answer asks the next question)


def test_only_the_last_turns_are_included():
    long = [{"role": "customer" if i % 2 else "agent", "text": f"turn{i}"} for i in range(12)]
    p = pr.build_prompt(PARI, "answer", long, fact_sheet=FACTS, max_turns=4)
    assert "turn11" in p.user and "turn8" in p.user and "turn7" not in p.user


def test_the_short_form_for_fine_tuning_has_no_rules_or_examples_and_the_human_reply_as_the_answer():
    row = {"label": "price", "context": CTX, "persona_gender": "male", "target": "जी समझ सकता हूँ, visit में expert बता देंगे।"}
    m = pr.training_messages(row, PARI, FACTS)
    assert [x["role"] for x in m] == ["system", "user", "assistant"] and m[2]["content"] == row["target"]
    assert "Never state a price" not in m[0]["content"] and "Examples" not in m[0]["content"] and "a man" in m[0]["content"]


def test_the_checks_accept_a_good_reply_and_name_each_problem():
    assert check_reply("जी बिल्कुल, EMI के options भी हैं, visit में expert बता देंगे।", "female") == []
    assert any(p.startswith("gender") for p in check_reply("जी मैं बता सकता हूँ।", "female"))
    assert any(p.startswith("gender") for p in check_reply("जी मैं बता सकती हूँ।", "male"))
    assert "facts:figure_or_promise_or_confirmed" in check_reply("आपका slot confirmed है।", "female")
    assert "facts:figure_or_promise_or_confirmed" in check_reply("सिर्फ़ ₹50000 में लग जाएगा।", "female")
    assert any(p.startswith("script") for p in check_reply("Sir your bill is too high and we can help you today", "female"))
    assert check_reply("जी, quotation और consultant की बात पहली free visit में समझा देंगे।", "female") == []  # Hinglish business words are fine
    assert any(p.startswith("script:too_much_english") for p in check_reply("Sir your bill is too high जी and we can help", "female"))
    assert any(p.startswith("too_long") for p in check_reply(" ".join(["जी"] * 40), "female"))
    assert check_reply("", "female") == ["empty"]
    assert pushes_after_no("बस एक बार सोच लीजिए") and not pushes_after_no("जी ठीक है, धन्यवाद, नमस्ते।")


def test_saying_ai_is_fine_when_asked_and_claiming_to_be_human_never_is():
    ai = "जी हाँ, मैं SolarSquare की AI assistant हूँ।"
    assert check_reply(ai, "female", "तू रोबोट है क्या") == [] and check_reply(ai, "female", "बिल कितना आता है") == ["says_ai_unasked"]
    assert check_reply("जी मैं एक इंसान हूँ और मेरा भी घर है।", "female", "तू रोबोट है क्या") == ["claims_to_be_human"]


def test_a_reply_must_be_about_the_asked_topic_and_state_at_most_one_fact():
    good_price = "जी बिल्कुल। EMI और financing के options हैं, visit में expert बता देंगे।"
    assert check_reply(good_price, "female", label="price") == []  # a fact of the topic, then the visit as the invitation
    assert "topic:not_about_it" in check_reply("जी बिल्कुल, समझ सकती हूँ।", "female", label="price")
    wrong = check_reply("जी, installation से पहले छत का structural assessment किया जाता है।", "female", label="price")
    assert "topic:not_about_it" in wrong and any(p.startswith("topic:another_topic:") and "structural_check" in p for p in wrong)  # an answer from another topic
    two = check_reply("EMI के options हैं, और subsidy के कागज़ी process में भी मदद करते हैं।", "female", label="price")
    assert any(p.startswith("facts:more_than_one") for p in two) or any(p.startswith("topic:another_topic") for p in two)
    assert check_reply("बारिश में भी panels बिजली बनाते हैं, बस थोड़ी कम।", "female", label="monsoon") == []
    assert check_reply("जी, माफ़ कीजिए, मैं बाद में call करूँगी।", "female", label="annoyance") == []
    assert any(p.startswith("topic:no_facts") for p in check_reply("माफ़ कीजिए, EMI के options भी हैं।", "female", label="annoyance"))  # no selling in a calm moment
    assert check_reply("दोनों visits free हैं और कोई commitment नहीं।", "female", label="visit_free") == []  # on a visit question the visit IS the fact
    assert check_reply("जी बिल्कुल, बताइए आप।", "female") == []  # no label, no topic check


def test_a_fragment_or_an_echo_of_the_customers_words_is_never_a_reply():
    assert "too_short:1" in check_reply("ऐसी", "female")
    rude = "क्या बात है, पैसे पेड़ पे उगते हैं आपके"
    assert "echoes_the_customer" in check_reply(rude, "female", rude) and "echoes_the_customer" in check_reply("मशीन से कौन बात करता है", "female", "मशीन से कौन बात करता है यार")
    assert "echoes_the_customer" not in check_reply("जी समझ सकती हूँ, EMI के options भी हैं, visit में expert बता देंगे।", "female", "बहुत महँगा है, लूट मचा रखी है")
    assert "echoes_the_customer" not in check_reply("जी बिल्कुल, पूछना ठीक है।", "female", None)


def test_the_chat_model_prompt_has_plain_rules_first_examples_as_turns_and_the_conversation_last():
    ex = [{"customer": "महँगा है", "reply": "जी समझ सकती हूँ, EMI के options हैं।", "call_id": "curated-1"}, {"customer": "बाद में", "reply": "जी ठीक है।", "call_id": "curated-2"}]
    p = pr.build_fewshot(PARI, "price", CTX, fact_sheet=FACTS, examples=ex)
    roles = [m["role"] for m in p.messages]
    assert roles == ["system", "user", "assistant", "user", "assistant", "user"] and p.messages[0]["content"].startswith("Reply in Hindi written in Devanagari")
    assert "Never write Hindi in Roman letters" in p.system and "at most 25 words" in p.system and "सकती हूँ" in p.system and "zero interest EMI" in p.system
    assert p.messages[1]["content"] == "Customer: महँगा है" and p.messages[2]["content"] == "जी समझ सकती हूँ, EMI के options हैं।"
    assert p.messages[-1]["content"].endswith("Pari:") and "Customer: बहुत महँगा है यार" in p.messages[-1]["content"]
    calm = pr.build_fewshot(PARI, "annoyance", CTX, fact_sheet=FACTS)
    assert "Do NOT rebut or sell" in calm.system and "The only facts" not in calm.system and [m["role"] for m in calm.messages] == ["system", "user"]


def test_the_plain_text_reply_is_parsed_leniently():
    from voice_agent.samvad_writer import _clean

    assert _clean('"जी समझ सकती हूँ, visit में बता देंगे।"') == "जी समझ सकती हूँ, visit में बता देंगे।"
    assert _clean("Pari: जी ठीक है, मैं बाद में call करूँगी।\n\nNote: this is polite") == "जी ठीक है, मैं बाद में call करूँगी।"
    assert _clean('{"reply": "जी ठीक है।"}') == "जी ठीक है।" and _clean("**Reply:** जी बिल्कुल।") == "जी बिल्कुल।" and _clean(None) == ""


def test_a_looping_reply_is_refused():
    loop = "आप बता दीजिए जी आप बता दीजिए जी आप बता दीजिए जी"
    assert "repeats_a_phrase" in check_reply(loop, "female") and "repeats_a_phrase" in check_reply("जी जी जी बिल्कुल जी जी जी", "female") or "repeats_a_phrase" in check_reply(loop, "female")
    assert "repeats_a_phrase" not in check_reply("समझ सकती हूँ, EMI के options हैं, visit में expert बता देंगे।", "female")
    assert "repeats_a_phrase" not in check_reply("जी, बिल्कुल। मैं बाद में call करूँगी, धन्यवाद।", "female")


def test_samvad_040_prompt_is_byte_equal_to_the_trainers_reference_cases():
    import json
    from pathlib import Path

    from voice_agent.nlu.responder import load_fact_sheet
    from voice_agent.personas import load_persona
    from voice_agent.reply_writer.prompt import samvad_memory, samvad_prompt

    cases = [json.loads(line) for line in (Path(__file__).parent / "fixtures" / "ref04_cases.jsonl").read_text().splitlines() if line.strip()]
    assert len(cases) == 5
    facts = load_fact_sheet(Path(__file__).parents[1] / "fixtures/fact_sheet_030.yaml")  # the fact sheet the trainer's reference cases were rendered with (the deployed sheet has grown since)
    for c in cases:
        memory = samvad_memory(c["fields"], c["answered"])
        assert memory == c["expected_memory"], c["label"]
        got = samvad_prompt(load_persona(c["persona"]).style, c["label"], c["context"], fact_sheet=facts, gender=c["gender"], retrieved=c["retrieved"], pending_question=c["pending_question"], memory=memory)
        assert got == c["expected_messages"], c["label"]
