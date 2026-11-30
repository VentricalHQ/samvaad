"""Create a cloned voice:  python scripts/clone_voice.py path/to/clip.wav --name <name> [--language mr-IN]
Prints the voice_id to put in .env as VOICE_ID. Only use a clip from someone who consented."""
import argparse

from sarvamai import SarvamAI

from voice_agent.config import load_settings

LANGUAGES = ["as-IN", "bn-IN", "en-IN", "gu-IN", "hi-IN", "kn-IN", "ml-IN", "mr-IN", "od-IN", "pa-IN", "ta-IN", "te-IN"]


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("clip")
    ap.add_argument("--name", required=True)
    ap.add_argument("--language", default="hi-IN", choices=LANGUAGES,
                    help="language of the clip and the voice (default hi-IN; mr-IN for Marathi)")
    args = ap.parse_args(argv)
    client = SarvamAI(api_subscription_key=load_settings().sarvam_api_key)
    with open(args.clip, "rb") as f:
        created = client.voice_cloning.create_voice(file=f, name=args.name, language=args.language)
    print("VOICE_ID=" + created.data.voice_id)


if __name__ == "__main__":
    main()
