from voice_agent.reply_writer import dataset as ds


def turn(idx, role, text, *labels):
    return {"idx": idx, "role": role, "text": text, "labels": list(labels)}


CALL = {"call_id": "c1", "agent_tier": "top", "lead_classification": "Hot", "quality": "good"}


def test_consecutive_turns_of_one_speaker_are_one_utterance_and_other_roles_are_dropped():
    u = ds.merge_utterances([turn(1, "agent", "जी"), turn(0, "customer", "नमस्ते"), turn(2, "agent", "बताइए"), turn(3, "other", "..."), turn(4, "customer", "ठीक है")])
    assert [(x["role"], x["text"], x["idxs"]) for x in u] == [("customer", "नमस्ते", [0]), ("agent", "जी बताइए", [1, 2]), ("customer", "ठीक है", [4])]


def test_the_moment_takes_its_most_specific_label():
    assert ds.moment_label([("answer", "bill"), ("objection", "price"), ("question", "visit_free")]) == ("objection", "price")
    assert ds.moment_label([("answer", "bill"), ("agent_act", "echo_ack")]) == ("answer", "bill")
    assert ds.moment_label([]) == ("other", "other")


def test_targets_that_are_filler_long_short_or_carry_a_masked_item_are_left_out():
    ok = "जी, EMI के options भी हैं, आप visit में देख लीजिए।"
    assert ds.target_problem(ok, ["rebuttal:price"]) is None
    assert ds.target_problem("हां जी ठीक है अच्छा", ["echo_ack"]) == "filler_only"
    assert ds.target_problem("हां जी", []) == "too_short"
    assert ds.target_problem(" ".join(["शब्द"] * 41), []) == "too_long"
    assert ds.target_problem("आपका नाम [name] है ना जी बताइए", []) == "placeholder"


def test_a_pair_has_the_context_label_and_the_agents_next_reply():
    turns = [turn(0, "agent", "नमस्ते जी, बिल कितना आता है?"), turn(1, "customer", "बहुत महँगा है", ("objection", "price")),
             turn(2, "agent", "जी समझ सकती हूँ, EMI के options भी हैं ।", ("agent_act", "rebuttal:price")), turn(3, "customer", "ठीक है")]
    pairs, dropped = ds.call_pairs(CALL, turns, [])
    assert len(pairs) == 1 and dropped["no_agent_reply"] == 1  # the last customer turn has no reply
    p = pairs[0]
    assert (p["kind"], p["label"], p["turn_index"]) == ("objection", "price", 1) and p["context"][-1] == {"role": "customer", "text": "बहुत महँगा है"}
    assert p["target"].startswith("जी समझ सकती हूँ") and p["agent_tier"] == "top" and p["source_gender"] == "female"


def test_a_known_name_or_number_is_masked_and_one_that_survives_drops_the_pair():
    turns = [turn(0, "customer", "मेरा नंबर 9876543210 है और मैं Rajesh बोल रहा हूँ"), turn(1, "agent", "जी बिल्कुल, मैं कल फ़ोन करूँगी आपको।", ("agent_act", "callback_set"))]
    pairs, _ = ds.call_pairs(CALL, turns, ["Rajesh"])
    text = pairs[0]["context"][-1]["text"]
    assert "9876543210" not in text and "Rajesh" not in text
    # a name in the reply that cannot be masked away is a placeholder: the pair is not learnable
    turns2 = [turn(0, "customer", "हाँ बोलिए"), turn(1, "agent", "जी मैं Rajesh बोल रही हूँ सोलरस्क्वायर से", ("agent_act", "pitch_visit"))]
    pairs2, dropped = ds.call_pairs(CALL, turns2, ["Rajesh"])
    assert pairs2 == [] and dropped["placeholder"] + dropped["pii"] == 1


def test_each_pair_is_written_for_both_persona_genders_with_the_oversampling_weight():
    pair = {"call_id": "c1", "turn_index": 1, "kind": "objection", "label": "price", "target": "जी मैं बता सकती हूँ।", "context": [
        {"role": "agent", "text": "मैं बोल रही हूँ।"}, {"role": "customer", "text": "बहुत महँगा है"}]}
    f, m = ds.both_genders(pair)
    assert (f["persona_gender"], m["persona_gender"]) == ("female", "male") and f["id"] != m["id"]
    assert f["target"] == "जी मैं बता सकती हूँ।" and m["target"] == "जी मैं बता सकता हूँ।"
    assert m["context"][0]["text"] == "मैं बोल रहा हूँ।" and m["context"][1]["text"] == "बहुत महँगा है"  # the customer's words are never changed
    assert f["weight"] == ds.OVERSAMPLE["objection"] > ds.OVERSAMPLE["answer"]
