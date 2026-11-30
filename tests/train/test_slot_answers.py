from voice_agent.train import slot_answers


def test_real_slot_answers_pass_and_other_text_does_not():
    assert slot_answers.is_slot_answer("500 se 600 sqft")
    assert slot_answers.is_slot_answer("Torrent Power se hai")
    assert not slot_answers.is_slot_answer("applied")  # an enum value, not speech
    assert not slot_answers.is_slot_answer("अच्छा. ठीक है. समझ गई. meter किसके नाम पर है?")  # a bot line
    assert not slot_answers.is_slot_answer("call mat karo")  # a stop request is not an answer


def test_collect_labels_everything_answer_without_duplicates():
    rows = slot_answers.collect()
    assert rows and {r["label"] for r in rows} == {"answer"}
    texts = [slot_answers.normalize(r["text"]) for r in rows]
    assert len(texts) == len(set(texts))
