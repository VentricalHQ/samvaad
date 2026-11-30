import pytest

from voice_agent.ingest.readonly import ReadOnlyDB


class FakeCollection:
    def __init__(self):
        self.calls = []

    def find(self, *a, **k):
        self.calls.append("find")
        return iter([{"call_id": "c1"}])

    def find_one(self, *a, **k):
        self.calls.append("find_one")
        return {"call_id": "c1"}

    def count_documents(self, *a, **k):
        self.calls.append("count_documents")
        return 1

    def insert_one(self, *a, **k):
        raise AssertionError("write reached the database")

    update_one = delete_many = drop = create_index = insert_one


class FakeDB:
    def __init__(self):
        self.coll = FakeCollection()
        self.dropped = False

    def __getitem__(self, name):
        return self.coll

    def drop_collection(self, name):
        self.dropped = True

    def list_collection_names(self):
        return ["a", "b"]


def test_reads_work_and_need_a_projection():
    db = ReadOnlyDB(FakeDB())
    c = db["calls"]
    assert list(c.find({"call_id": "c1"}, {"transcription": 1})) == [{"call_id": "c1"}]
    assert c.find_one({"call_id": "c1"}, {"_id": 1}) == {"call_id": "c1"}
    assert c.count_documents({}) == 1
    with pytest.raises(ValueError):
        c.find({"call_id": "c1"})  # no projection: refuse, so a whole document is never pulled by accident
    with pytest.raises(ValueError):
        c.find_one({"call_id": "c1"})


@pytest.mark.parametrize("name", ["insert_one", "insert_many", "update_one", "update_many", "replace_one", "delete_one", "delete_many",
                                  "drop", "create_index", "drop_index", "bulk_write", "find_one_and_update", "aggregate", "rename"])
def test_no_write_or_index_method_is_exposed(name):
    c = ReadOnlyDB(FakeDB())["calls"]
    with pytest.raises(AttributeError):
        getattr(c, name)


def test_the_database_exposes_only_collections_and_names():
    db = ReadOnlyDB(FakeDB())
    for name in ("drop_collection", "command", "create_collection", "client"):
        with pytest.raises(AttributeError):
            getattr(db, name)
    assert db.collection_names() == ["a", "b"]


def test_an_allowlist_keeps_the_wrapper_off_every_other_collection():
    db = ReadOnlyDB(FakeDB(), allowed=("ozonetel_call_logs", "lead"))
    assert db["lead"].count_documents({}) == 1
    for name in ("project", "users", "ozonetel_call_logs2"):
        with pytest.raises(PermissionError):
            db[name]
    assert ReadOnlyDB(FakeDB())["anything"].count_documents({}) == 1        # no allowlist: unchanged


@pytest.mark.parametrize("projection", [{"response.Apikey": 1}, {"customer.phone_number": 1}, {"customer": 1}, {"response.Phone": 1}, {"email_id": 1},
                                        {"_id": 0}, {"response.Status": 0}, {"a": {"$slice": 1}}])
def test_deny_fields_refuses_projections_that_could_return_secrets_or_everything(projection):
    c = ReadOnlyDB(FakeDB(), deny_fields=("apikey", "phone", "email", "customer"))["calls"]
    with pytest.raises(ValueError):
        c.find({}, projection)
    with pytest.raises(ValueError):
        c.find_one({}, projection)


def test_deny_fields_lets_a_plain_inclusion_projection_through():
    c = ReadOnlyDB(FakeDB(), deny_fields=("apikey", "phone", "email", "customer"))["calls"]
    assert c.find_one({}, {"response.Status": 1, "lead_id": 1, "_id": 0}) == {"call_id": "c1"}


def test_allow_fields_exempts_exact_keys_from_the_deny_list():
    db = ReadOnlyDB(FakeDB(), deny_fields=("customer", "name"), allow_fields=("customer.first_name",))
    c = db["lead"]
    assert c.find_one({}, {"customer.first_name": 1, "_id": 0}) == {"call_id": "c1"}
    for denied in ({"customer.phone_number": 1}, {"customer.first_name.x": 1}, {"customer": 1}):
        with pytest.raises(ValueError):
            c.find_one({}, denied)
