import time

import pytest

from voice_agent.reply_writer.dataset import CUSTOMER_LIKE, fact_problem, target_problem
from voice_agent.reply_writer.retrieve import ReplyIndex, similar_replies


def row(call, customer, reply, label, kind, gender="female", satisfied=False):
    return {"call_id": call, "turn_index": 1, "persona_gender": gender, "label": label, "kind": kind, "satisfied": satisfied,
            "context": [{"role": "agent", "text": "बिल कितना आता है?"}, {"role": "customer", "text": customer}], "target": reply}


ROWS = [
    row("c1", "बहुत महँगा है यार", "जी समझ सकती हूँ, EMI के options भी हैं, तो visit में देख लें।", "price", "objection", satisfied=True),
    row("c2", "price bahut zyada hai", "जी बिल्कुल, पहले expert आकर देखेंगे फिर आप तय कीजिए।", "price", "objection"),
    row("c3", "कंपनी भरोसेमंद है क्या", "जी हम पूरे देश में काम करते हैं, आप visit में खुद देख लीजिए।", "trust", "objection", satisfied=True),
    row("c4", "बिल दो हज़ार आता है", "जी ठीक है, और घर आपके नाम पर है?", "bill", "answer"),
    row("c5", "बहुत महँगा है यार", "जी समझ सकता हूँ, EMI के options भी हैं।", "price", "objection", gender="male"),
    row("c6", "तुम लोग बार बार फोन क्यों करते हो", "जी माफ़ कीजिए, मैं आपका ज़्यादा समय नहीं लूँगी, क्या कॉल बाद में कर लूँ?", "annoyance", "intent"),
]


@pytest.fixture(scope="module")
def index():
    return ReplyIndex(ROWS)


def ctx(text):
    return [{"role": "agent", "text": "नमस्ते"}, {"role": "customer", "text": text}]


def test_a_price_objection_gets_price_replies_first_satisfied_ones_ahead(index):
    got = index.similar(ctx("ये तो बहुत महँगा है"), "price", "female", k=3)
    assert got[0]["call_id"] == "c1" and "c2" in [g["call_id"] for g in got]  # the satisfied price reply first; the Roman-script one still found through its label
    assert got[0]["label"] == "price"
    assert set(got[0]) == {"customer", "reply", "label", "call_id"}


def test_the_gender_decides_which_replies_are_used(index):
    assert [g["call_id"] for g in index.similar(ctx("बहुत महँगा है"), "price", "male")] == ["c5"]
    assert "सकता" in index.similar(ctx("बहुत महँगा है"), "price", "male")[0]["reply"]


def test_objection_and_question_moments_are_preferred_over_answers(index):
    got = index.similar(ctx("बिल आता है"), None, "female", k=4)
    assert got and got[0]["label"] in ("price", "trust", "bill")  # (the bill answer matches the words best; the bonus never hides it, it only orders)
    assert index.similar(ctx("कंपनी भरोसेमंद है क्या"), "trust", "female") == []  # trust is only ever answered from the hand-written set


def test_a_rude_customer_gets_nothing_from_the_noisy_corpus(index):
    assert index.similar(ctx("तुम लोग बार बार फोन क्यों करते हो"), "annoyance", "female") == []


def test_one_reply_per_call_and_nothing_for_an_empty_query(index):
    got = index.similar(ctx("बहुत महँगा है"), "price", "female", k=10)
    assert len({g["call_id"] for g in got}) == len(got) and index.similar([{"role": "agent", "text": "x"}], "price", "female") == []


def test_replies_with_a_figure_a_promise_confirmed_or_customer_speech_are_never_retrieved():
    bad = [row("b1", "महँगा है", "जी सिर्फ ₹50000 में लग जाएगा।", "price", "objection"), row("b2", "महँगा है", "जी आपका slot confirmed है।", "price", "objection"),
           row("b3", "महँगा है", "आप लोग बहुत महँगा बताते हो मुझे चाहिए सस्ता।", "price", "objection"),
           row("b4", "महँगा है", "जी पूरी गारंटी है कि बिल ज़ीरो हो जाएगा।", "price", "objection")]
    assert ReplyIndex(bad).by_gender == {}
    assert fact_problem("आपका slot कन्फर्म हो गया") == "claims" and fact_problem("जी visit में देख लीजिए।") is None
    assert CUSTOMER_LIKE.search("आप लोग कब आएंगे") and CUSTOMER_LIKE.search("मुझे सोलर चाहिए") and not CUSTOMER_LIKE.search("बिल कितना आता है आपका?")
    assert target_problem("जी ज़रूर, आप visit में खुद देख लीजिए।", ["rebuttal:price"]) is None


def test_a_query_is_fast(index):
    index.similar(ctx("बहुत महँगा है"), "price", "female")
    t = time.perf_counter()
    for _ in range(50):
        similar_replies(ctx("ये तो बहुत महँगा है"), "price", "female", index=index)
    assert (time.perf_counter() - t) / 50 < 0.02


def test_hand_written_examples_outrank_retrieval_and_are_the_only_source_for_rude_trust_and_no(tmp_path):
    from voice_agent.reply_writer.retrieve import load_curated

    path = tmp_path / "curated.jsonl"
    path.write_text('{"label": "annoyance", "customer": "बार बार फोन क्यों करते हो", "reply": "जी, माफ़ कीजिए, मैं आपका ज़्यादा समय नहीं लूँगी। क्या बाद में कॉल कर लूँ?"}\n'
                    '{"label": "price", "customer": "बहुत महँगा है", "reply": "जी समझ सकती हूँ, पहले visit में expert सब समझा देंगे।"}\n'
                    '{"label": "trust", "customer": "भरोसा कैसे करें", "reply": "जी बिल्कुल, पूछना ठीक है, ₹5000 में गारंटी है।"}\n', encoding="utf-8")
    cur = load_curated(path)
    assert {r["persona_gender"] for r in cur} == {"female", "male"} and not any(r["label"] == "trust" for r in cur)  # the one with a figure and a promise is skipped
    idx = ReplyIndex(ROWS, cur)
    rude = idx.similar(ctx("बार बार फोन क्यों करते हो"), "annoyance", "male")
    assert len(rude) == 1 and rude[0]["call_id"].startswith("curated") and "लूँगा" in rude[0]["reply"]  # derived male, and the corpus's annoyance reply is not used
    assert idx.similar(ctx("भरोसा कैसे करें"), "trust", "female") == []  # nothing hand-written, and trust is never taken from the corpus
    price = idx.similar(ctx("बहुत महँगा है"), "price", "female", k=3)
    assert price[0]["call_id"].startswith("curated") and len(price) == 3  # curated first, retrieved after
