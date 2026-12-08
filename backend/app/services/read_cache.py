"""Records that are looked up again and again while one request is answered, loaded once.

Kept on the session only, never between requests, and dropped as soon as anything is written,
so what is read is always what is in the database.
"""

from __future__ import annotations

from collections.abc import Callable

from sqlalchemy import event, select
from sqlalchemy.orm import Session

KEY = "read_cache"


def cached[T](session: Session, name: str, load: Callable[[], T]) -> T:
    if session.new or session.dirty or session.deleted:  # unsaved changes: read them fresh
        session.info.pop(KEY, None)
    store = session.info.get(KEY)
    if store is None or name not in store:
        value = load()  # may save pending changes first, which drops the cache
        session.info.setdefault(KEY, {})[name] = value
        return value
    return store[name]


def grouped(session: Session, model, column: str) -> dict:
    """All rows of a table, oldest first, listed under their value of `column`."""
    def load():
        found: dict = {}
        for row in session.scalars(select(model).order_by(model.id)):
            found.setdefault(getattr(row, column), []).append(row)
        return found

    return cached(session, f"{model.__tablename__}.{column}", load)


def _drop(session: Session, *_args) -> None:
    session.info.pop(KEY, None)


for _name in ("after_flush", "after_commit", "after_rollback", "after_soft_rollback"):
    event.listen(Session, _name, _drop)
