import pytest

from voice_agent.reply_writer.gender import first_person_gender, to_gender


@pytest.mark.parametrize("fem, masc", [
    ("मैं आपको बता सकती हूँ।", "मैं आपको बता सकता हूँ।"),
    ("मैं बोल रही हूं सोलरस्क्वायर से।", "मैं बोल रहा हूं सोलरस्क्वायर से।"),
    ("मैं समझती हूँ कि बिल ज़्यादा है।", "मैं समझता हूँ कि बिल ज़्यादा है।"),
    ("मैं visit रख देती हूँ।", "मैं visit रख देता हूँ।"),
    ("मैं कल फ़ोन करूँगी।", "मैं कल फ़ोन करूँगा।"),
    ("ठीक है, मैं भेज दूँगी।", "ठीक है, मैं भेज दूँगा।"),
    ("मैं बात कर रही थी।", "मैं बात कर रहा था।"),
])
def test_first_person_forms_convert_both_ways(fem, masc):
    assert to_gender(fem, "male") == masc and to_gender(masc, "female") == fem
    assert first_person_gender(fem) == "female" and first_person_gender(masc) == "male"
    assert to_gender(fem, "female") == fem and to_gender(masc, "male") == masc  # already right: untouched


def test_other_people_and_the_customer_are_never_changed():
    text = "हमारी expert आपके घर आती है और आप तय करती हैं तो ठीक है।"  # the expert and the customer are not the speaker
    assert to_gender(text, "male") == text and first_person_gender(text) is None
    assert to_gender("बिल कम हो जाती है और मशीन चलती है।", "male") == "बिल कम हो जाती है और मशीन चलती है।"  # no हूँ: not the speaker
    assert to_gender("आपको कितनी बचत होती है?", "male") == "आपको कितनी बचत होती है?"


def test_a_mixed_reply_is_made_consistent():
    text = "मैं बता सकती हूँ, और मैं देखता हूँ।"
    assert first_person_gender(text) == "mixed"
    assert to_gender(text, "female") == "मैं बता सकती हूँ, और मैं देखती हूँ।"
    assert to_gender(text, "male") == "मैं बता सकता हूँ, और मैं देखता हूँ।"


def test_nothing_gendered_is_left_alone():
    assert first_person_gender("जी, बिल कितना आता है?") is None
    assert to_gender("जी, बिल कितना आता है?", "male") == "जी, बिल कितना आता है?"
