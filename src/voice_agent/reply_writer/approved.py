"""Approved replies for a moment (TECH-91): what Samvaad's own model is shown as "adapt one of these", byte-exact with the 0.3.0 training prompt (samvad-writer/build4.py).

Pool per label: the approved library replies (library_items: status approved, kind rebuttal or reassure, type == label, persona NULL or the persona's id, in position order); when there are none,
the satisfied concern replies for that topic that pass check_reply and are at most 20 words. Score: Jaccard over the lowercase word sets of the customer's last turn and each candidate; the top two by
(-score, index), in the persona's gender. The pool is read from the database (read only) and kept for POOL_TTL_S, so new approved rows are picked up within a minute."""
import re
import threading
import time
from collections import defaultdict

from voice_agent.reply_writer.gender import to_gender

POOL_TTL_S = 60.0
MAX_WORDS = 20
# a label the classifier emits that the library files under another type (Ashwin's chat rows: wrong number and stop calling are "dnc", and so on)
LABEL_TYPE = {"wrong_person": "dnc", "wrong_number": "dnc", "other": "off_topic"}


SUBSIDY_WORD = re.compile(r"सब्सिडी|subsidy|अनुदान|सूर्य\s*घर|surya\s*ghar", re.I)
SUBSIDY_FIGURE = re.compile(r"[0-9०-९]|हज़ार|हजार|लाख|करोड़|₹|रुपये|रुपए|\brs\b|%|प्रतिशत|percent"  # a digit, a figure word, money
                            r"|दिन|हफ़्ते|हफ्ते|सप्ताह|महीने|महीना|साल|\b(?:days?|weeks?|months?|years?)\b"  # a time span
                            r"|जनवरी|फरवरी|मार्च|अप्रैल|मई|जून|जुलाई|अगस्त|सितंबर|अक्टूबर|नवंबर|दिसंबर|\b(?:january|february|march|april|june|july|august|september|october|november|december)\b", re.I)


def states_subsidy_figure(text: str) -> bool:
    """Ashwin's rule: Pari never states a subsidy amount or timing (the scheme ends 1 Jan 2027). A stored reply that talks about the subsidy AND carries a figure, a number word or a time span
    ("78,000", "1,08,000", "1 से डेढ़ महीने") must not be shown to the writer as an approved example. The database rows are not changed; the live pool just does not use them."""
    return bool(SUBSIDY_WORD.search(text) and SUBSIDY_FIGURE.search(text))


def words(text: str) -> set[str]:
    return set(re.findall(r"[^\s।,.?!]+", text.lower()))


def similarity(a: str, b: str) -> float:
    x, y = words(a), words(b)
    return len(x & y) / len(x | y) if x | y else 0.0


class ApprovedPool:
    def __init__(self, library: list[tuple[str, str, str | None]], concern: list[tuple[str, str, str]] | None = None):
        """`library`: [(type, text, persona)] in position order (already status approved, kind rebuttal/reassure); `concern`: [(topic, concern_text, reply_text)] satisfied ones."""
        self.library: dict[str, list[tuple[str, str | None]]] = defaultdict(list)
        for typ, text, persona in library:
            if states_subsidy_figure(text):
                continue
            self.library[typ].append((text.strip(), persona))
        self.concern: dict[str, list[str]] = defaultdict(list)
        from voice_agent.reply_writer.checks import check_reply

        for topic, concern_text, reply in concern or []:
            reply = (reply or "").strip()
            if reply and len(reply.split()) <= MAX_WORDS and not states_subsidy_figure(reply) and not check_reply(reply, "female", concern_text, label=topic):
                self.concern[topic].append(reply)

    def retrieve(self, label: str | None, customer: str, gender: str, persona: str = "pari", exclude: str | None = None) -> list[str]:
        """The two best approved replies for the moment, in the persona's gender; [] when there is nothing (the prompt then has no block)."""
        if not label:
            return []
        pool = [t for t, p in self.library.get(label, []) if p in (None, persona)] or [t for t, p in self.library.get(LABEL_TYPE.get(label, ""), []) if p in (None, persona)] \
            or self.concern.get(label, [])
        pool = [t for t in pool if t != exclude]
        best = sorted(range(len(pool)), key=lambda i: (-similarity(customer, pool[i]), i))[:2]
        return [to_gender(pool[i], gender) for i in best]

    # ------------------------------------------------------------------ the shared pool of this process
    _shared: "ApprovedPool | None" = None
    _loaded_at = 0.0
    _lock = threading.Lock()

    @classmethod
    def shared(cls, loader=None) -> "ApprovedPool":
        """The pool read from the database, at most POOL_TTL_S old; an empty one when the database cannot be read (no block, the prompt is the plain short form)."""
        with cls._lock:
            if cls._shared is None or time.monotonic() - cls._loaded_at > POOL_TTL_S:
                try:
                    cls._shared = (loader or load_from_database)()
                except Exception:
                    cls._shared = cls._shared or cls([])
                cls._loaded_at = time.monotonic()
            return cls._shared


def load_from_database() -> "ApprovedPool":
    from voice_agent.train import corpus

    conn = corpus.connect()
    try:
        conn.execute("SET default_transaction_read_only = on")
        with conn.cursor() as cur:
            cur.execute("SELECT type, text, persona FROM library_items WHERE status = 'approved' AND kind IN ('rebuttal', 'reassure') ORDER BY position")
            library = cur.fetchall()
            cur.execute("SELECT topic, concern_text, reply_text FROM concern_replies WHERE satisfied")
            concern = cur.fetchall()
    finally:
        conn.close()
    return ApprovedPool(library, concern)
