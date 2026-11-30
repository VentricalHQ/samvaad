from voice_agent.train.textnorm import classifier_normalize as norm
from voice_agent.train.textnorm import skeleton


def test_spelling_variants_normalise_alike():
    assert norm("बहुत महंगा है") == norm("बहुत महँगा है")  # anusvara / chandrabindu
    assert norm("ज़रूर") == norm("जरूर") and norm("फ़ोन") == norm("फोन")  # nukta
    assert norm("सोचूंगा") == norm("सोचुंगा") and norm("पूछना") == norm("पुछना")  # long and short vowels
    assert norm("haan ji") == norm("han ji") and norm("nahiiiii") == "nahi" and norm("nahiii") == "nahi" and norm("मॉल") == norm("मोल")


def test_the_skeleton_is_shared_by_devanagari_and_roman_hindi():
    assert skeleton("महंगा") == skeleton("महँगा") == skeleton("mehenga") == skeleton("mehnga") == skeleton("mahanga") == "mhng"
    assert skeleton("बहुत") == skeleton("bahut") == "bht"
    assert norm("bill 3000 aata hai") == "bill 3000 ata hai" and norm("kyaaaa") == "kya"
    assert skeleton("छत") == skeleton("chhat")
    assert skeleton("3000 आता है") == "3000 t h"  # digits are kept as they are
    assert skeleton("") == "" and skeleton("  ") == ""


def test_the_parsers_normalize_is_untouched():
    from voice_agent.nlu.parsers import normalize

    assert normalize("महंगा") != normalize("महँगा")  # the classifier's own normaliser is the one that unifies them


def test_skeleton_words_drop_the_short_ones_that_collide():
    from voice_agent.train.textnorm import skeleton_words

    assert skeleton_words("बहुत महंगा है") == "bht mhng" and skeleton_words("bahut mehenga hai") == "bht mhng"
    assert skeleton_words("haan ji 3000") == "3000" and skeleton_words("haan ji") == "_"


def test_roman_training_text_gives_devanagari_spellings_the_same_skeleton_features():
    from voice_agent.train.classifier import IntentClassifier

    rows = [("bahut mehenga hai", "price"), ("itna mehnga hai", "price"), ("haan ji", "answer"), ("theek hai", "answer")] * 3
    model = IntentClassifier().fit([t for t, _ in rows], [y for _, y in rows])
    vocabulary = dict(model.pipeline.named_steps["features"].transformer_list)["skeleton"].named_steps["vec"].vocabulary_ \
        if hasattr(dict(model.pipeline.named_steps["features"].transformer_list)["skeleton"], "named_steps") \
        else dict(model.pipeline.named_steps["features"].transformer_list)["skeleton"].vocabulary_
    assert {"mhng", "bht"} <= set(vocabulary)  # learned from the Roman text
    features = model.pipeline.named_steps["features"]
    for spelling in ("बहुत महंगा है", "बहुत महँगा है"):
        assert dict(features.transformer_list)["skeleton"].transform([spelling]).nnz == 2  # both words of it are known skeleton features
