"""Create a Sarvam pronunciation dictionary and print its id (set TTS_DICT_ID to use it). LIVE: one API call.

    python scripts/make_pron_dict.py --word solar --say सोलर [--word bill --say बिल] [--language hi-IN]

Limits (Sarvam): 10 dictionaries per user, 100 words each, 1 MB. Supported by bulbul:v3 and bulbul:v4-flash.
The words are replaced by their `--say` spelling before the text is spoken. Lines are NOT regenerated automatically:
audio made with a dictionary is cached under a different key, so regenerate the lines that matter with --force.
"""
import argparse
import io
import json

from sarvamai import SarvamAI

from voice_agent.config import load_settings


def build_payload(words: list[str], says: list[str], language: str = "hi-IN") -> dict:
    if len(words) != len(says) or not words:
        raise SystemExit("give each --word a matching --say")
    return {"pronunciations": {language: dict(zip(words, says))}}


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--word", action="append", default=[])
    ap.add_argument("--say", action="append", default=[])
    ap.add_argument("--language", default="hi-IN")
    args = ap.parse_args(argv)
    payload = build_payload(args.word, args.say, args.language)
    client = SarvamAI(api_subscription_key=load_settings().sarvam_api_key)
    data = json.dumps(payload, ensure_ascii=False).encode("utf-8")
    created = client.pronunciation_dictionary.create(file=("pronunciations.json", io.BytesIO(data), "application/json"))
    print("TTS_DICT_ID=" + str(created.dictionary_id))


if __name__ == "__main__":
    main()
