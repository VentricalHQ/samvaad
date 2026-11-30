from voice_agent.train import corpus


class Cursor:
    def __init__(self, rows):
        self.rows, self.sql = rows, None

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False

    def execute(self, sql):
        self.sql = sql

    def fetchall(self):
        return self.rows


class Conn:
    def __init__(self, rows):
        self.rows = rows

    def cursor(self):
        return Cursor(self.rows)


ROWS = [("c1", 3, " बहुत महंगा है ", "price", "objection", "llm", 0.9, "क्या आप interested हैं?", None, True),
        ("c1", 5, "haan", "answer", "intent", "llm", 0.8, "meter आपके नाम पर है?", "बहुत महंगा है", True),
        ("c1", 5, "haan", "hold", "intent", "human", None, "meter आपके नाम पर है?", "बहुत महंगा है", True),  # a human label wins; the llm one is kept
        ("c2", 2, "complaint wali baat", "complaint", "intent", "parser", "0.7", None, None, True),
        ("c2", 4, "kuch bhi", "weird_label", "intent", "llm", 0.5, "x", None, True),
        ("c2", 6, "warranty kitni hai", "warranty_general", "question", "llm", 0.9, "x", None, True),
        ("c3", 1, "  ", "price", "objection", "llm", 0.5, "x", None, True)]


def test_labels_are_mapped_and_unknown_ones_counted():
    assert corpus.map_label("Objection:Price") == "price" and corpus.map_label("complaint") == "annoyance"
    assert corpus.map_label("none") == "answer" and corpus.map_label("weird") is None and corpus.map_label(None) is None


def test_load_corpus_keeps_source_confidence_and_previous_agent_line():
    rows, stats = corpus.load_corpus(Conn(ROWS))
    assert [r["label"] for r in rows] == ["price", "hold", "annoyance", "question"]
    assert rows[0]["text"] == "बहुत महंगा है" and rows[0]["prev"] == "क्या आप interested हैं?" and rows[1]["prev_customer"] == "बहुत महंगा है" and rows[0]["label_source"] == "llm"
    assert rows[1]["label_source"] == "human" and rows[1]["confidence"] is None and rows[1]["llm_label"] == "answer"
    assert rows[2]["confidence"] == 0.7 and rows[2]["label_source"] == "parser" and rows[3]["label"] == "question"
    assert stats == {"rows": 4, "calls": 2, "dropped_labels": {"weird_label": 1, "price": 1}}


def test_each_turn_gets_a_summary_of_the_earlier_labels_in_its_call():
    rows = [{"call_id": "c", "turn_index": 2, "label": "answer"}, {"call_id": "c", "turn_index": 1, "label": "price"},
            {"call_id": "c", "turn_index": 5, "label": "hold"}, {"call_id": "d", "turn_index": 1, "label": "answer"}]
    by = {(r["call_id"], r["turn_index"]): r["summary"] for r in corpus.add_history(rows)}
    assert by[("c", 1)] == "turns=0" and by[("d", 1)] == "turns=0"
    assert by[("c", 2)] == "objection=price turns=1" and by[("c", 5)] == "objection=price turns=2"


def test_answer_other_and_language_kinds_map_to_classes_and_keep_the_slot():
    rows = [("c1", 1, "3000 aata hai", "bill", "answer", "llm", 0.9, "q?", None, True), ("c1", 2, "haan", "unspecified", "answer", "llm", 0.9, "q?", None, True),
            ("c1", 3, "hmm", "other", "other", "llm", 0.8, "q?", None, True), ("c1", 4, "english mein", "language", "intent", "llm", 0.8, "q?", None, True)]
    loaded, _ = corpus.load_corpus(Conn(rows))
    assert [(r["label"], r["slot"]) for r in loaded] == [("answer", "bill"), ("answer", "unspecified"), ("other", None), ("language", None)]


def test_unlabelled_turns_of_analysed_calls_are_implicit_answers_only_on_request():
    rows = [("c1", 1, "haan ji", None, None, None, None, "q?", None, True), ("c1", 2, "kal", None, None, None, None, "q?", "haan ji", False),
            ("c1", 3, "mehenga", "price", "objection", "llm", 0.9, "q?", "kal", True),
            ("c1", 3, "mehenga", "pricing_q", "question", "llm", 0.9, "q?", "kal", True)]  # same turn, two kinds: the objection wins
    plain, stats = corpus.load_corpus(Conn(rows))
    assert [r["label"] for r in plain] == ["price"] and stats["dropped_labels"] == {"(unlabelled)": 2}
    withs, _ = corpus.load_corpus(Conn(rows), implicit_answers=True)
    assert [(r["text"], r["label"], r["label_source"]) for r in withs] == [("haan ji", "answer", "implicit"), ("mehenga", "price", "llm")]


def test_a_call_is_never_split_and_the_split_is_about_80_10_10():
    rows = [{"call_id": f"call{i % 300}", "text": str(i), "label": "answer"} for i in range(3000)]
    parts = corpus.split_by_call(rows)
    homes = {}
    for name, part in parts.items():
        for r in part:
            assert homes.setdefault(r["call_id"], name) == name
    sizes = [len({r["call_id"] for r in parts[k]}) for k in ("train", "val", "test")]
    assert sum(sizes) == 300 and 210 <= sizes[0] <= 270 and sizes[2] >= 10
    assert corpus.split_by_call(rows) == parts  # stable
    assert corpus.split_of("c1", 0) == corpus.split_of("c1", 0)


def test_gold_sample_is_distinct_capped_and_spread_over_labels():
    rows = [{"call_id": "c", "turn_index": i, "text": f"ans {i % 50}", "label": "answer", "prev": "q"} for i in range(500)]
    rows += [{"call_id": "c", "turn_index": 600 + i, "text": f"price {i}", "label": "price", "prev": "q"} for i in range(5)]
    gold = corpus.gold_sample(rows, n=20)
    assert len(gold) == 20 and len({g["text"] for g in gold}) == 20
    assert sum(g["llm_label"] == "price" for g in gold) == 5  # the rare label is fully represented
    assert all(g["label"] == "" and g["status"] == "gold_candidate" for g in gold)


def test_label_policy_drops_noise_and_turns_acks_after_a_question_into_answers():
    rows = [{"text": "[inaudible]", "label": "other", "prev": "[inaudible]"}, {"text": "Hello", "label": "other", "prev": "x"},
            {"text": "haan ji", "label": "other", "prev": "meter aapke naam par hai?"}, {"text": "haan ji", "label": "other", "prev": "Ji ji."},
            {"text": "bahut mehenga hai", "label": "price", "prev": "x"}, {"text": "ok", "label": "answer", "prev": "x"}]
    kept, stats = corpus.apply_label_policy(rows)
    assert stats == {"noise_dropped": 2, "acks_to_answer": 1}
    assert [(r["text"], r["label"]) for r in kept] == [("haan ji", "answer"), ("haan ji", "other"), ("bahut mehenga hai", "price"), ("ok", "answer")]
    assert kept[0]["label_source"] == "other->answer"
    assert corpus.is_ack("ठीक है सर") and not corpus.is_ack("haan lekin mehenga hai") and not corpus.is_ack("")


def test_subsample_caps_one_label_and_keeps_the_rest_whole():
    rows = [{"call_id": f"c{i}", "turn_index": 1, "label": "other"} for i in range(50)] + [{"call_id": "d", "turn_index": 1, "label": "price"}] * 3
    out = corpus.subsample(rows, "other", 10, seed=1)
    assert sum(r["label"] == "other" for r in out) == 10 and sum(r["label"] == "price" for r in out) == 3
    assert corpus.subsample(rows, "other", 10, seed=1) == out  # stable


# ---- Ashwin's rules: no model trains on in-person meeting recordings, non-sales or unclassified calls, or Marathi (non-Hindi) calls

class _Cursor:
    def __init__(self, cur):
        self.cur = cur

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False

    def execute(self, sql):
        self.cur.execute(sql)

    def fetchall(self):
        return self.cur.fetchall()


class SqliteConn:
    def __init__(self, db):
        self.db = db

    def cursor(self):
        return _Cursor(self.db.cursor())


def sales_db():
    """A stand-in for the corpus database: one call of every call_kind, each with a labelled customer turn, and the training_calls view."""
    import sqlite3

    db = sqlite3.connect(":memory:")
    db.executescript("""
        CREATE TABLE source_calls (call_id TEXT PRIMARY KEY, call_kind TEXT, language TEXT, source TEXT, quality TEXT, batch INT, meta TEXT);
        CREATE TABLE call_turns (call_id TEXT, idx INT, role TEXT, text TEXT, PRIMARY KEY (call_id, idx));
        CREATE TABLE turn_labels (call_id TEXT, idx INT, label TEXT, label_kind TEXT, source TEXT, confidence REAL, worked INT);
        CREATE TABLE call_analyses (call_id TEXT PRIMARY KEY);
        CREATE VIEW training_calls AS SELECT * FROM source_calls WHERE call_kind IN ('original', 'tele_fresh', 'tele_followup') AND language = 'hi';
    """)
    kinds = ["original", "tele_fresh", "tele_followup", "in_person", "non_sales", "unknown", "marathi_tele", "unknown_language"]
    for kind in kinds:  # the last two are sales calls of an allowed kind in the wrong or an unknown language
        call_kind = "tele_fresh" if kind in ("marathi_tele", "unknown_language") else kind
        language = {"marathi_tele": "mr", "unknown_language": None}.get(kind, "hi")
        db.execute("INSERT INTO source_calls VALUES (?, ?, ?, 'transcription_LRM_v1', NULL, NULL, NULL)", (kind, call_kind, language))
        db.execute("INSERT INTO call_turns VALUES (?, 1, 'agent', 'kya aap interested hain?')", (kind,))
        db.execute("INSERT INTO call_turns VALUES (?, 2, 'customer', ?)", (kind, f"bahut mehenga hai {kind}"))
        db.execute("INSERT INTO turn_labels VALUES (?, 2, 'price', 'objection', 'llm', 0.9, NULL)", (kind,))
        db.execute("INSERT INTO turn_labels VALUES (?, 1, 'ask_bill', 'agent_act', 'llm', 0.9, 1)", (kind,))
        db.execute("INSERT INTO call_analyses VALUES (?)", (kind,))
    return db


def test_calls_that_are_not_in_the_training_view_are_never_loaded():
    rows, stats = corpus.load_corpus(SqliteConn(sales_db()))
    assert sorted(r["call_id"] for r in rows) == ["original", "tele_followup", "tele_fresh"]
    for banned in ("in_person", "non_sales", "unknown", "marathi_tele", "unknown_language"):
        assert banned not in {r["call_id"] for r in rows} and not any(banned in r["text"] for r in rows)
    with_implicit, _ = corpus.load_corpus(SqliteConn(sales_db()), implicit_answers=True)  # the unlabelled-answer path goes through the view too
    assert {r["call_id"] for r in with_implicit} == {"original", "tele_followup", "tele_fresh"}


def test_the_reply_choosers_pairs_come_only_from_training_calls():
    from voice_agent.train import chooser

    db = sales_db()
    for kind in ("original", "in_person", "unknown", "marathi_tele"):  # an agent move after the customer turn in some calls
        db.execute("INSERT INTO call_turns VALUES (?, 3, 'agent', 'ek rebuttal')", (kind,))
        db.execute("INSERT INTO turn_labels VALUES (?, 3, 'rebuttal:price', 'agent_act', 'llm', 0.9, 1)", (kind,))
    pairs, _ = chooser.pairs_from_corpus(SqliteConn(db))
    assert {p["call_id"] for p in pairs} == {"original"}


def test_every_corpus_query_joins_the_training_view():
    from voice_agent.train import chooser
    import inspect

    assert "JOIN training_calls" in corpus.QUERY
    assert "JOIN training_calls" in inspect.getsource(chooser.pairs_from_corpus)


def add_prod_calls(db):
    """Production calls: batches 1-3 with quality tags, all tele_fresh and Hindi, so only the batch filter keeps them out."""
    for call_id, batch, quality in (("po1", 1, "good"), ("po2", 2, "bad"), ("po3", 3, "average"), ("po9", None, "good")):
        db.execute("INSERT INTO source_calls VALUES (?, 'tele_fresh', 'hi', 'prod_ozonetel', ?, ?, NULL)", (call_id, quality, batch))
        db.execute("INSERT INTO call_turns VALUES (?, 1, 'agent', 'kya aap interested hain?')", (call_id,))
        db.execute("INSERT INTO call_turns VALUES (?, 2, 'customer', ?)", (call_id, f"bahut mehenga hai {call_id}"))
        db.execute("INSERT INTO turn_labels VALUES (?, 2, 'price', 'objection', 'llm', 0.9, NULL)", (call_id,))
        db.execute("INSERT INTO call_analyses VALUES (?)", (call_id,))


def test_production_batches_are_left_out_unless_asked_for_and_keep_their_quality_tag():
    db = sales_db()
    add_prod_calls(db)
    base, _ = corpus.load_corpus(SqliteConn(db))
    assert not any(r["call_id"].startswith("po") for r in base)  # the original recipe never sees production calls
    assert sorted(r["call_id"] for r in base) == ["original", "tele_followup", "tele_fresh"]
    two, _ = corpus.load_corpus(SqliteConn(db), prod_batches=2, batch_expr="tc.batch")
    prod = {r["call_id"]: r for r in two if r["call_id"].startswith("po")}
    assert sorted(prod) == ["po1", "po2"]  # batches 1..2: not 3, and not a call without a batch
    assert prod["po1"]["quality"] == "good" and prod["po2"]["quality"] == "bad" and prod["po1"]["call_source"] == "prod_ozonetel"
    assert all(r["quality"] is None for r in two if not r["call_id"].startswith("po"))
    # the view still decides which calls exist at all: a Marathi or in-person production call is never loaded
    db.execute("INSERT INTO source_calls VALUES ('po_mr', 'tele_fresh', 'mr', 'prod_ozonetel', 'good', 1, NULL)")
    db.execute("INSERT INTO source_calls VALUES ('po_ip', 'in_person', 'hi', 'prod_ozonetel', 'good', 1, NULL)")
    for cid in ("po_mr", "po_ip"):
        db.execute("INSERT INTO call_turns VALUES (?, 2, 'customer', 'bahut mehenga hai')", (cid,))
        db.execute("INSERT INTO turn_labels VALUES (?, 2, 'price', 'objection', 'llm', 0.9, NULL)", (cid,))
    assert not {r["call_id"] for r in corpus.load_corpus(SqliteConn(db), prod_batches=3, batch_expr="tc.batch")[0]} & {"po_mr", "po_ip"}


def test_production_batches_come_from_pipeline_jobs_done_calls():
    db = sales_db()
    add_prod_calls(db)
    db.execute("CREATE TABLE pipeline_jobs (call_id TEXT, batch INTEGER, stage TEXT)")
    for call_id, batch, stage in (("po1", 1, "done"), ("po2", 2, "done"), ("po3", 2, "labelling"), ("po9", None, "done")):
        db.execute("INSERT INTO pipeline_jobs VALUES (?, ?, ?)", (call_id, batch, stage))
    one, _ = corpus.load_corpus(SqliteConn(db), prod_batches=1)
    assert sorted(r["call_id"] for r in one if r["call_id"].startswith("po")) == ["po1", "po9"]  # batch 1, and the done test set (batch NULL); not batch 2, not unfinished
    two, _ = corpus.load_corpus(SqliteConn(db), prod_batches=2)
    assert sorted(r["call_id"] for r in two if r["call_id"].startswith("po")) == ["po1", "po2", "po9"]  # po3 is still labelling: a call is never half-used
    assert "pipeline_jobs" in corpus.build_query(1) and "pipeline_jobs" not in corpus.build_query(1, "tc.batch")


def test_the_batch_expression_follows_the_schema():
    assert "tc.batch BETWEEN 1 AND 3" in corpus.build_query(3, "tc.batch")
    assert "(tc.meta->>'batch')::int BETWEEN 1 AND 3" in corpus.build_query(3, "(tc.meta->>'batch')::int")
    assert "BETWEEN" not in corpus.build_query(None) and "IS DISTINCT FROM 'prod_ozonetel'" in corpus.QUERY


def test_the_choosers_agent_moves_come_only_from_good_production_calls():
    from voice_agent.train import chooser

    db = sales_db()
    add_prod_calls(db)
    for cid in ("po1", "po2", "po3", "original"):
        db.execute("INSERT INTO call_turns VALUES (?, 3, 'agent', 'ek rebuttal')", (cid,))
        db.execute("INSERT INTO turn_labels VALUES (?, 3, 'rebuttal:price', 'agent_act', 'llm', 0.9, 1)", (cid,))
    pairs, _ = chooser.pairs_from_corpus(SqliteConn(db), prod_batches=3, batch_expr="tc.batch")
    assert {p["call_id"] for p in pairs} == {"original", "po1"}  # the bad and average production calls give no agent moves
