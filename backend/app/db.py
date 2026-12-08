"""Engine and session handling for the single SQLite database."""

from __future__ import annotations

from collections.abc import Iterator

from sqlalchemy import create_engine, event, inspect, text
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session

from . import config, models

_engines: dict[str, Engine] = {}


def get_engine() -> Engine:
    url = config.db_url()
    engine = _engines.get(url)
    if engine is None:
        config.db_path().parent.mkdir(parents=True, exist_ok=True)
        engine = create_engine(url, connect_args={"check_same_thread": False})

        @event.listens_for(engine, "connect")
        def _enable_foreign_keys(dbapi_connection, _record):
            cursor = dbapi_connection.cursor()
            cursor.execute("PRAGMA foreign_keys=ON")
            cursor.close()

        _engines[url] = engine
    return engine


def reset_engines() -> None:
    for engine in _engines.values():
        engine.dispose()
    _engines.clear()


# Columns added after the first release. create_all makes new tables but never changes an
# existing one, so an older database gets these added here. (table, column, SQL type)
NEW_COLUMNS = [
    ("product_items", "active", "INTEGER NOT NULL DEFAULT 1"),
    ("requests", "promised_date", "DATE"),
    ("requests", "approval", "VARCHAR(10) NOT NULL DEFAULT 'approved'"),
    ("request_lines", "unit_price", "FLOAT"),
    ("request_lines", "promised_date", "DATE"),
    ("suppliers", "email", "VARCHAR(200)"),
    ("quotes", "freight", "FLOAT NOT NULL DEFAULT 0"),
    ("quotes", "tax_pct", "FLOAT NOT NULL DEFAULT 0"),
    ("supplier_drafts", "kind", "VARCHAR(10) NOT NULL DEFAULT 'enquiry'"),
    ("supplier_drafts", "ref_id", "INTEGER"),
    ("supplier_drafts", "tag", "VARCHAR(40) NOT NULL DEFAULT ''"),
    ("supplier_drafts", "asks", "TEXT"),
]


def _add_missing_columns(engine: Engine) -> None:
    present = inspect(engine)
    with engine.begin() as connection:
        for table, column, sql_type in NEW_COLUMNS:
            if present.has_table(table) and column not in {
                    c["name"] for c in present.get_columns(table)}:
                connection.execute(text(f"ALTER TABLE {table} ADD COLUMN {column} {sql_type}"))


def init_db() -> None:
    engine = get_engine()
    models.Base.metadata.create_all(engine)
    _add_missing_columns(engine)


def new_session() -> Session:
    return Session(get_engine(), expire_on_commit=False)


def get_session() -> Iterator[Session]:
    with new_session() as session:
        yield session
