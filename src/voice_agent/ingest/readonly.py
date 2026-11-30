"""A read-only face for a MongoDB database. Only find, find_one and count_documents (and listing collection names) exist on it:
every write, index and admin method is simply not there. find and find_one need a projection so a whole document is never pulled by accident."""


class ReadOnlyCollection:
    __slots__ = ("_c", "_deny", "_allow")

    def __init__(self, collection, deny_fields=None, allow_fields=None):
        self._c = collection
        self._deny = tuple(d.lower() for d in deny_fields) if deny_fields else None
        self._allow = frozenset(allow_fields or ())

    def _check(self, projection) -> None:
        if not projection:
            raise ValueError("a projection is required")
        if self._deny is None:
            return
        # with deny_fields only a plain inclusion projection is allowed ({"a.b": 1}), so nothing but the named fields comes back
        for key, value in projection.items():
            if key != "_id" and value != 1:
                raise ValueError(f"only inclusion projections are allowed here, got {key!r}: {value!r}")
            if key == "_id" and value not in (0, 1):
                raise ValueError("bad _id projection")
            if key not in self._allow and any(d in key.lower() for d in self._deny):
                raise ValueError(f"field {key!r} is denied")
        if all(k == "_id" for k in projection):
            raise ValueError("a projection must name fields")

    def find(self, filter, projection=None, **kw):
        self._check(projection)
        return self._c.find(filter, projection, **kw)

    def find_one(self, filter, projection=None, **kw):
        self._check(projection)
        return self._c.find_one(filter, projection, **kw)

    def count_documents(self, filter, **kw):
        return self._c.count_documents(filter, **kw)


class ReadOnlyDB:
    """`allowed`: the only collections that can be opened (for a database where the user can write elsewhere, e.g. production)."""
    __slots__ = ("_db", "_allowed", "_deny", "_allow")

    def __init__(self, db, allowed=None, deny_fields=None, allow_fields=None):
        self._db = db
        self._allowed = frozenset(allowed) if allowed is not None else None
        self._deny = deny_fields
        self._allow = allow_fields

    def __getitem__(self, name: str) -> ReadOnlyCollection:
        if self._allowed is not None and name not in self._allowed:
            raise PermissionError(f"collection {name!r} is not allowed")
        return ReadOnlyCollection(self._db[name], self._deny, self._allow)

    def collection_names(self) -> list[str]:
        return self._db.list_collection_names()


def connect(uri: str, db_name: str, allowed=None, deny_fields=None, allow_fields=None) -> ReadOnlyDB:
    from pymongo import MongoClient

    return ReadOnlyDB(MongoClient(uri, serverSelectionTimeoutMS=15000)[db_name], allowed=allowed, deny_fields=deny_fields, allow_fields=allow_fields)
