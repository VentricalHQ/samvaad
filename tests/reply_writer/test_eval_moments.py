from voice_agent.reply_writer import eval_moments as em


def row(i, label):
    return {"id": f"r{i}", "label": label, "kind": "objection", "messages": [{"role": "system", "content": "You are Pari, a woman."},
            {"role": "user", "content": "Conversation so far:\nPari: बिल कितना आता है?\nCustomer: बहुत महँगा है\nयार सच में\nPari: जी समझ सकती हूँ\nCustomer: पर क्यों\n\nWrite Pari's next reply."},
            {"role": "assistant", "content": "x"}]}


def test_the_moments_are_picked_like_gen_py_half_harsh_half_rest_with_a_fixed_seed():
    rows = [row(i, "price" if i % 2 else "bill") for i in range(40)]
    a, b = em.pick(rows, 10), em.pick(rows, 10)
    assert [r["id"] for r in a] == [r["id"] for r in b] and len(a) == 10
    assert sum(r["label"] in em.HARSH for r in a) == 5 and all(r["label"] in em.HARSH for r in a[:5])


def test_the_conversation_is_read_back_from_the_prompt_with_continuation_lines():
    turns = em.turns_of(row(1, "price"))
    assert turns == [{"role": "agent", "text": "बिल कितना आता है?"}, {"role": "customer", "text": "बहुत महँगा है यार सच में"}, {"role": "agent", "text": "जी समझ सकती हूँ"},
                     {"role": "customer", "text": "पर क्यों"}]
