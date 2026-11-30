"""Detect Marathi calls without a model, from the share of Marathi-only marker words in the call's text.

    python -m voice_agent.ingest.language        # (re)classify all calls and print the counts

language: 'mr' when the markers are >= 10% of the call's words, 'mixed-mr' from 3%, else 'hi' (Hindi / Hinglish; also any call with too little text).
Calibrated on 19 hand-read untyped calls: the Marathi ones sit at 17-23% markers, the Hindi / Hinglish ones at 0-1.2%, so the thresholds sit in the gap.
The markers are words Hindi does not use (आहे, नाही, काय, तुम्ही, मला, सांगा ...); words both languages share (करते, बरोबर ...) are left out.
"""
import os
import re

MR_THRESHOLD = 0.10
MIXED_THRESHOLD = 0.03
MIN_TOKENS = 30

MARKERS_DEVANAGARI = frozenset("""आहे आहेत नाही नको काय तुम्ही तुम्हाला तुमचं तुमचा तुमची तुमच्या आपण मला माझी माझा माझं मी होय बरं झालं झाले करतो घेतो देतो
बोलतो सांगा बघा पाहिजे म्हणजे मग काही इथे तिथे कसं कसा असतं असते होतं आम्ही आमचं आमचा आमची आमच्या त्याचं त्यांचं लागेल लागतं आलो गेलो""".split())
MARKERS_LATIN = frozenset("aahe ahe aaheat tumhi tumhala amhi mhanje karto sanga pahije bagha nako".split())  # not karte / kay / mala: Hinglish uses them

_TOKEN = re.compile(r"[ऀ-ॿ]+|[A-Za-z]+")


def marker_share(texts) -> tuple[int, int]:
    """(Marathi marker words, all words) in these texts."""
    markers = total = 0
    for text in texts:
        for word in _TOKEN.findall(text or ""):
            total += 1
            markers += word in MARKERS_DEVANAGARI or word.lower() in MARKERS_LATIN
    return markers, total


def classify(markers: int, tokens: int) -> str:
    if tokens < MIN_TOKENS:
        return "hi"
    share = markers / tokens
    return "mr" if share >= MR_THRESHOLD else "mixed-mr" if share >= MIXED_THRESHOLD else "hi"


def apply(conn, chunk: int = 50) -> dict:
    """Set `language` on every call; returns {language: count}."""
    ids = [r[0] for r in conn.execute("SELECT call_id FROM source_calls ORDER BY call_id").fetchall()]
    for k in range(0, len(ids), chunk):
        part = ids[k:k + chunk]
        shares = {cid: [0, 0] for cid in part}
        for cid, text in conn.execute("SELECT call_id, text FROM call_turns WHERE call_id = ANY(%s)", (part,)):
            m, n = marker_share([text])
            shares[cid][0] += m
            shares[cid][1] += n
        for cid, (m, n) in shares.items():
            conn.execute("UPDATE source_calls SET language = %s WHERE call_id = %s", (classify(m, n), cid))
    return dict(conn.execute("SELECT language, count(*) FROM source_calls GROUP BY 1 ORDER BY 1").fetchall())


def main() -> None:
    import psycopg
    from dotenv import load_dotenv

    load_dotenv()
    with psycopg.connect(os.environ["DATABASE_URL"], autocommit=True) as conn:
        for lang, n in apply(conn).items():
            print(f"{lang}: {n}")


if __name__ == "__main__":
    main()
