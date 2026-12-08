"""Table base, the IST time type, and the rules that keep records and history safe."""

from __future__ import annotations

from datetime import datetime

from sqlalchemy import DateTime, event
from sqlalchemy.orm import DeclarativeBase, Session
from sqlalchemy.types import TypeDecorator

from app.timeutil import IST

APPEND_ONLY_TABLES = ("stock_ledger", "request_events", "order_events", "item_min_level_changes",
                      "proposal_events", "bom_changes", "item_prices",
                      "request_approvals", "rfqs", "quotes", "quote_lines", "awards",
                      "award_lines", "award_decisions", "purchase_orders", "po_lines",
                      "goods_receipts", "po_closures", "agent_runs",
                      "request_reasons", "request_snapshots",
                      "need_checks", "request_priorities",
                      "sales_history", "rfq_dispatches", "negotiation_rounds",
                      "negotiation_sent", "dispatches", "division_budgets",
                      "delivery_confirmations",
                      "agreed_prices", "po_sendings", "po_confirmations",
                      "inbox_messages", "inbox_readings", "inbox_outcomes",
                      "automation_settings", "supplier_drafts", "draft_decisions",
                      "offer_suggestions", "po_changes", "po_change_decisions",
                      "order_date_changes", "part_specs", "part_documents",
                      "alternatives", "alternative_decisions", "substitution_uses",
                      "market_notices", "market_checks", "market_reviews", "material_matches")


class RecordProtectedError(Exception):
    """Raised when code tries to delete a record or edit an append-only history row."""


class Base(DeclarativeBase):
    pass


class IstDateTime(TypeDecorator):
    """Stores IST wall-clock time, returns timezone-aware IST, and refuses naive datetimes."""

    impl = DateTime
    cache_ok = True

    def process_bind_param(self, value: datetime | None, dialect):
        if value is None:
            return None
        if value.tzinfo is None:
            raise ValueError("Times must carry a timezone and are stored in IST.")
        return value.astimezone(IST).replace(tzinfo=None)

    def process_result_value(self, value: datetime | None, dialect):
        return None if value is None else value.replace(tzinfo=IST)


@event.listens_for(Session, "before_flush")
def _protect_records(session: Session, _flush_context, _instances) -> None:
    if session.deleted:
        raise RecordProtectedError("Records are never deleted.")
    for obj in session.dirty:
        table = getattr(obj, "__table__", None)
        if (
            table is not None
            and table.name in APPEND_ONLY_TABLES
            and session.is_modified(obj, include_collections=False)
        ):
            raise RecordProtectedError(f"{table.name} rows are never edited.")


def _install_triggers(_target, connection, **_kwargs) -> None:
    """The database refuses deletes everywhere and edits on history tables, even for raw SQL."""
    for table in Base.metadata.sorted_tables:
        name = table.name
        connection.exec_driver_sql(
            f"CREATE TRIGGER IF NOT EXISTS no_delete_{name} BEFORE DELETE ON {name} "
            "BEGIN SELECT RAISE(ABORT, 'Records are never deleted.'); END;"
        )
        if name in APPEND_ONLY_TABLES:
            connection.exec_driver_sql(
                f"CREATE TRIGGER IF NOT EXISTS no_update_{name} BEFORE UPDATE ON {name} "
                "BEGIN SELECT RAISE(ABORT, 'History rows are never edited.'); END;"
            )


event.listen(Base.metadata, "after_create", _install_triggers)
