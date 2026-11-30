"""Names in Devanagari: the sheet's Latin names are matched by their consonant skeleton, and introductions are scrubbed by pattern."""
import pytest

from voice_agent.ingest import names
from voice_agent.ingest.mongo_calls import scrub


@pytest.mark.parametrize("latin, dev", [
    ("Rajesh", "राजेश"), ("Suresh", "सुरेश"), ("Shivesh", "शिवेश"), ("Tripathi", "त्रिपाठी"), ("Mahendra", "महेन्द्र"),
    ("Sidharth", "सिद्धार्थ"), ("Rahul", "राहुल"), ("Satish", "सतीश"), ("Bhumika", "भूमिका"), ("Deepika", "दीपिका"),
    ("Kumar", "कुमार"), ("Harjas", "हरजस"), ("Akash", "आकाश"), ("Priya", "प्रिया")])
def test_a_latin_name_and_its_devanagari_spelling_share_a_skeleton(latin, dev):
    assert names.skeleton_latin(latin) == names.skeleton_devanagari(dev) != ""


@pytest.mark.parametrize("text, terms, expected", [
    ("नमस्ते राजेश जी, कैसे हैं", ["Rajesh Kumar"], "नमस्ते [name] जी, कैसे हैं"),
    ("राजेश कुमार जी बोल रहे हैं?", ["Rajesh Kumar"], "[name] [name] जी बोल रहे हैं?"),
    ("रवि जी वो बता रहे थे", ["Ravi"], "[name] जी वो बता रहे थे"),        # a short name only before जी / सर / मैम
    ("रवि की छत", ["Ravi"], "रवि की छत"),
    ("सर जी बताइए", ["Sara"], "सर जी बताइए"),                              # सर / जी are never names
    ("जयपुर कब तक आ रहे हैं", ["Rajesh"], "जयपुर कब तक आ रहे हैं"),        # places stay
    ("Namaste Rajesh ji", ["Rajesh"], "Namaste [name] ji")])
def test_sheet_names_are_scrubbed_in_devanagari_too(text, terms, expected):
    assert scrub(text, terms) == expected


@pytest.mark.parametrize("text, expected", [
    ("मेरा नाम शिवेश त्रिपाठी है", "मेरा नाम [name] है"),
    ("जी मेरा नाम सर शिवेश है", "जी मेरा नाम सर [name] है"),
    ("मैं नेहा बोल रही हूँ सोलर स्क्वायर से", "मैं [name] बोल रही हूँ सोलर स्क्वायर से"),
    ("हां जी मैं सोलर स्क्वायर से बोल रही हूं", "हां जी मैं सोलर स्क्वायर से बोल रही हूं"),
    ("मैं अमित सोलर स्क्वायर से बोल रहा हूं", "मैं [name] सोलर स्क्वायर से बोल रहा हूं"),
    ("main Rahul SolarSquare se bol raha hoon", "main [name] SolarSquare se bol raha hoon"),
    ("my name is Amit Shah", "my name is [name]"),
    ("mera naam Neha hai", "mera naam [name] hai"),
    ("bill kitna aata hai", "bill kitna aata hai"),
    ("meter kiske naam pe registered hai", "meter kiske naam pe registered hai"),    # "in whose name", not an introduction
    ("आपके नाम पे रजिस्टर्ड है", "आपके नाम पे रजिस्टर्ड है"),
    ("mera naam pe nahi hai", "mera naam pe nahi hai")])
def test_introductions_are_scrubbed_by_pattern(text, expected):
    assert scrub(text, []) == expected


def test_a_name_from_an_introduction_is_scrubbed_everywhere_in_that_call():
    from voice_agent.ingest import mongo_calls as mc

    turns = [{"speaker": "Agent", "transcript": "जी मेरा नाम शिवेंद्र त्रिपाठी है सोलर स्क्वायर से"},
             {"speaker": "Customer", "transcript": "हां त्रिपाठी जी बताइए"},
             {"speaker": "Agent", "transcript": "शिवेंद्र जी ने बताया था"}]
    _, out = mc.shape({"call_id": "C", "transcription": turns}, {"call_id": "C", "customer_name": "Asha"}, "x")
    assert [t["text"] for t in out] == ["जी मेरा नाम [name] है सोलर स्क्वायर से", "हां [name] जी बताइए", "[name] जी ने बताया था"]
    assert names.introduced("मेरा नाम शिवेंद्र त्रिपाठी है") == ["शिवेंद्र", "त्रिपाठी"]
    assert names.introduced("bill kitna aata hai") == []


@pytest.mark.parametrize("text, terms, common, expected", [
    ("Mr. Rajesh Pathak", ["Rajesh"], (), "Mr. [name] [name]"),                                   # a surname after a masked first name
    ("हां जी अंकित Pathak सर से", ["Pathak"], (), "हां जी [name] [name] सर से"),                    # a first name before a masked one
    ("Namaste Rajesh ji", ["Rajesh"], (), "Namaste [name] ji"),                                    # greetings and honorifics are not names
    ("Aap Rajesh ji", ["Rajesh"], ("aap",), "Aap [name] ji"),                                      # words common across calls are not names
    ("आपका Rajesh जी", ["Rajesh"], ("आपका",), "आपका [name] जी"),
    ("Sir Suresh baat kar raha tha Solar Square se", [], (), "Sir [name] baat kar raha tha Solar Square se"),
    ("मैं अंकित बात कर रहा हूँ", [], (), "मैं [name] बात कर रहा हूँ"),
    ("main Anil baat kar rahi hoon", [], (), "main [name] baat kar rahi hoon"),
    ("aap se baat kar raha tha", [], (), "aap se baat kar raha tha"),                              # no name before it
    ("Mr. Pathak ji se baat", [], (), "Mr. [name] ji se baat"),
    ("Mrs. Gupta bol rahi hain", [], (), "Mrs. [name] bol rahi hain"),
    ("श्री वर्मा जी", [], (), "श्री [name] जी"),
    ("sir Mr kya hai", [], (), "sir Mr kya hai")])                                                  # no word after the title
def test_leaks_adjacent_names_titles_and_agent_introductions(text, terms, common, expected):
    assert scrub(text, terms, common=frozenset(common)) == expected
