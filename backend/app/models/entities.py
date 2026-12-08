"""Tables from SPEC section 4.

Status values, stock on hand, stock cover, overdue flags and days of stock left are computed
from the data when needed. They are never stored.
"""

from __future__ import annotations

from datetime import date, datetime

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    Date,
    Float,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
    text,
)
from sqlalchemy.orm import Mapped, mapped_column

from .base import Base, IstDateTime

ROLES = ("admin", "purchase_manager", "store_manager", "production", "procurement",
         "viewer", "engineer", "quality")
DIVISIONS = ("AF9 Accessories Assembly", "Kit Assembly", "RHD / RHE Assembly", "Plastic Parts")
ITEM_KINDS = ("finished_good", "sub_assembly", "raw_material", "consumable")
ORIGINS = ("import", "local")
LEDGER_TYPES = ("opening", "receipt", "issue", "adjustment")
REQUEST_SOURCES = ("item", "product")
REQUEST_STATUSES = ("requested", "ordered", "received", "cancelled")
BATCH_STATUSES = ("planned", "in_production", "completed")
ORDER_STATUSES = ("received", "in_progress", "ready", "closed")
PROPOSAL_STATUSES = ("pending", "approved", "rejected", "superseded")
BOM_ACTIONS = ("add", "change", "remove")
SCRAP_REASONS = ("defective", "damaged", "wrong_spec", "process_loss", "other")
PRICE_SOURCES = ("request", "quote")
APPROVALS = ("pending", "approved", "rejected")
QUOTE_SOURCES = ("typed", "read", "agreed")
PO_SEND_METHODS = ("email", "by_hand")
INBOX_OUTCOMES = ("applied", "dismissed")
AWARD_DECISIONS = ("approved", "rejected")
REJECT_REASONS = ("defective", "damaged", "wrong_spec", "short_shelf_life", "other")
ALERT_STATES = ("ok", "low", "out")
NOTIFICATION_TYPES = ("item_low", "item_out", "request_raised", "request_received")


def _in(column: str, values: tuple[str, ...]) -> str:
    return f"{column} IN ({', '.join(repr(v) for v in values)})"


class User(Base):
    __tablename__ = "users"
    __table_args__ = (CheckConstraint(_in("role", ROLES), name="ck_users_role"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    name: Mapped[str] = mapped_column(String(120))
    email: Mapped[str] = mapped_column(String(200), unique=True)
    password_hash: Mapped[str] = mapped_column(String(200))
    role: Mapped[str] = mapped_column(String(20))
    active: Mapped[bool] = mapped_column(Boolean, default=True)


class Supplier(Base):
    __tablename__ = "suppliers"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    name: Mapped[str] = mapped_column(String(160), unique=True)
    email: Mapped[str | None] = mapped_column(String(200), nullable=True)


class Item(Base):
    __tablename__ = "items"
    __table_args__ = (
        CheckConstraint(_in("division", DIVISIONS), name="ck_items_division"),
        CheckConstraint(_in("kind", ITEM_KINDS), name="ck_items_kind"),
        CheckConstraint("origin IS NULL OR " + _in("origin", ORIGINS), name="ck_items_origin"),
        CheckConstraint("min_level >= 0", name="ck_items_min_level"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    code: Mapped[str] = mapped_column(String(40), unique=True)
    name: Mapped[str] = mapped_column(String(160))
    division: Mapped[str] = mapped_column(String(40))
    supplier_id: Mapped[int] = mapped_column(ForeignKey("suppliers.id"))
    uom: Mapped[str] = mapped_column(String(12), default="pcs")
    min_level: Mapped[int] = mapped_column(Integer)
    kind: Mapped[str] = mapped_column(String(20))
    origin: Mapped[str | None] = mapped_column(String(10), nullable=True)
    customer: Mapped[str | None] = mapped_column(String(160), nullable=True)
    raw_material: Mapped[str | None] = mapped_column(String(160), nullable=True)
    cavity: Mapped[int | None] = mapped_column(Integer, nullable=True)
    cycle_seconds: Mapped[float | None] = mapped_column(Float, nullable=True)
    machine_tonnes: Mapped[int | None] = mapped_column(Integer, nullable=True)
    shot_weight: Mapped[float | None] = mapped_column(Float, nullable=True)
    runner_weight: Mapped[float | None] = mapped_column(Float, nullable=True)


class Product(Base):
    __tablename__ = "products"
    __table_args__ = (CheckConstraint(_in("division", DIVISIONS), name="ck_products_division"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    code: Mapped[str] = mapped_column(String(40), unique=True)
    name: Mapped[str] = mapped_column(String(160))
    division: Mapped[str] = mapped_column(String(40))


class ProductItem(Base):
    __tablename__ = "product_items"
    __table_args__ = (CheckConstraint("qty_per_unit >= 1", name="ck_product_items_qty"),)

    product_id: Mapped[int] = mapped_column(ForeignKey("products.id"), primary_key=True)
    item_id: Mapped[int] = mapped_column(ForeignKey("items.id"), primary_key=True)
    qty_per_unit: Mapped[int] = mapped_column(Integer)
    # A part taken off a BOM is kept, switched off, so history and old batches stay readable.
    active: Mapped[bool] = mapped_column(Boolean, default=True, server_default=text("1"))


class ItemComponent(Base):
    """A part of a sub-assembly: what an in-house assembly is made from."""

    __tablename__ = "item_components"
    __table_args__ = (
        CheckConstraint("qty_per_unit >= 1", name="ck_item_components_qty"),
        CheckConstraint("assembly_item_id != component_item_id", name="ck_item_components_self"),
    )

    assembly_item_id: Mapped[int] = mapped_column(ForeignKey("items.id"), primary_key=True)
    component_item_id: Mapped[int] = mapped_column(ForeignKey("items.id"), primary_key=True)
    qty_per_unit: Mapped[int] = mapped_column(Integer)
    active: Mapped[bool] = mapped_column(Boolean, default=True, server_default=text("1"))


class BomChange(Base):
    """Who changed a bill of materials, when, how and why. Rows are never edited."""

    __tablename__ = "bom_changes"
    __table_args__ = (CheckConstraint(_in("action", BOM_ACTIONS), name="ck_bom_changes_action"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    product_id: Mapped[int | None] = mapped_column(ForeignKey("products.id"), nullable=True,
                                                   index=True)
    assembly_item_id: Mapped[int | None] = mapped_column(ForeignKey("items.id"), nullable=True,
                                                         index=True)
    item_id: Mapped[int] = mapped_column(ForeignKey("items.id"))
    action: Mapped[str] = mapped_column(String(8))
    old_qty: Mapped[int | None] = mapped_column(Integer, nullable=True)
    new_qty: Mapped[int | None] = mapped_column(Integer, nullable=True)
    reason: Mapped[str | None] = mapped_column(String(300), nullable=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"))
    created_at: Mapped[datetime] = mapped_column(IstDateTime)


class StockLedger(Base):
    __tablename__ = "stock_ledger"
    __table_args__ = (
        CheckConstraint(_in("type", LEDGER_TYPES), name="ck_ledger_type"),
        CheckConstraint(
            "(type IN ('opening', 'receipt') AND qty > 0) "
            "OR (type = 'issue' AND qty < 0) "
            "OR (type = 'adjustment' AND qty != 0)",
            name="ck_ledger_sign",
        ),
        CheckConstraint(
            "type != 'adjustment' OR (reason IS NOT NULL AND length(trim(reason)) > 0)",
            name="ck_ledger_adjustment_reason",
        ),
        CheckConstraint(
            "reference_type IS NULL OR reference_type IN ('request', 'batch')",
            name="ck_ledger_reference_type",
        ),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    item_id: Mapped[int] = mapped_column(ForeignKey("items.id"), index=True)
    type: Mapped[str] = mapped_column(String(12))
    qty: Mapped[int] = mapped_column(Integer)
    reference_type: Mapped[str | None] = mapped_column(String(12), nullable=True)
    reference_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    reason: Mapped[str | None] = mapped_column(Text, nullable=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"))
    created_at: Mapped[datetime] = mapped_column(IstDateTime, index=True)


class Request(Base):
    __tablename__ = "requests"
    __table_args__ = (
        CheckConstraint(_in("source", REQUEST_SOURCES), name="ck_requests_source"),
        CheckConstraint(_in("approval", APPROVALS), name="ck_requests_approval"),
        CheckConstraint(_in("status", REQUEST_STATUSES), name="ck_requests_status"),
        CheckConstraint(
            "(source = 'item' AND product_id IS NULL AND product_qty IS NULL) "
            "OR (source = 'product' AND product_id IS NOT NULL AND product_qty > 0)",
            name="ck_requests_mode",
        ),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    number: Mapped[str] = mapped_column(String(20), unique=True)
    source: Mapped[str] = mapped_column(String(10))
    product_id: Mapped[int | None] = mapped_column(ForeignKey("products.id"), nullable=True)
    product_qty: Mapped[int | None] = mapped_column(Integer, nullable=True)
    status: Mapped[str] = mapped_column(String(12))
    requested_by: Mapped[int] = mapped_column(ForeignKey("users.id"))
    note: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(IstDateTime, index=True)
    # The date the supplier promised delivery, entered when the request is marked Ordered.
    promised_date: Mapped[date | None] = mapped_column(Date, nullable=True)
    # Whether an admin has approved it. A request waits as "pending" until then and cannot be
    # ordered. Requests made before approvals existed count as approved.
    approval: Mapped[str] = mapped_column(String(10), default="approved",
                                          server_default=text("'approved'"))


class RequestLine(Base):
    __tablename__ = "request_lines"
    __table_args__ = (
        CheckConstraint("qty > 0", name="ck_request_lines_qty"),
        CheckConstraint("unit_price IS NULL OR unit_price > 0", name="ck_request_lines_price"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    request_id: Mapped[int] = mapped_column(ForeignKey("requests.id"), index=True)
    item_id: Mapped[int] = mapped_column(ForeignKey("items.id"), index=True)
    qty: Mapped[int] = mapped_column(Integer)
    # The price per unit the supplier quoted, entered when the request is marked Ordered.
    unit_price: Mapped[float | None] = mapped_column(Float, nullable=True)
    # A date for this line when it differs from the request's promised date (another supplier).
    promised_date: Mapped[date | None] = mapped_column(Date, nullable=True)


class RequestEvent(Base):
    __tablename__ = "request_events"
    __table_args__ = (CheckConstraint(_in("status", REQUEST_STATUSES), name="ck_request_events"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    request_id: Mapped[int] = mapped_column(ForeignKey("requests.id"), index=True)
    status: Mapped[str] = mapped_column(String(12))
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"))
    created_at: Mapped[datetime] = mapped_column(IstDateTime)


class RequestApproval(Base):
    """An admin's decision on a request. Rows are never edited."""

    __tablename__ = "request_approvals"
    __table_args__ = (CheckConstraint("decision IN ('approved', 'rejected')",
                                      name="ck_request_approvals"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    request_id: Mapped[int] = mapped_column(ForeignKey("requests.id"), index=True)
    decision: Mapped[str] = mapped_column(String(10))
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"))
    note: Mapped[str | None] = mapped_column(String(300), nullable=True)
    created_at: Mapped[datetime] = mapped_column(IstDateTime)


class Batch(Base):
    __tablename__ = "batches"
    __table_args__ = (
        CheckConstraint(_in("status", BATCH_STATUSES), name="ck_batches_status"),
        CheckConstraint("qty > 0", name="ck_batches_qty"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    batch_no: Mapped[str] = mapped_column(String(20), unique=True)
    product_id: Mapped[int] = mapped_column(ForeignKey("products.id"))
    qty: Mapped[int] = mapped_column(Integer)
    status: Mapped[str] = mapped_column(String(14))
    created_by: Mapped[int] = mapped_column(ForeignKey("users.id"))
    created_at: Mapped[datetime] = mapped_column(IstDateTime)
    started_at: Mapped[datetime | None] = mapped_column(IstDateTime, nullable=True)
    completed_at: Mapped[datetime | None] = mapped_column(IstDateTime, nullable=True)


class BatchItem(Base):
    __tablename__ = "batch_items"
    __table_args__ = (CheckConstraint("qty_consumed > 0", name="ck_batch_items_qty"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    batch_id: Mapped[int] = mapped_column(ForeignKey("batches.id"), index=True)
    item_id: Mapped[int] = mapped_column(ForeignKey("items.id"))
    qty_consumed: Mapped[int] = mapped_column(Integer)


class ItemPrice(Base):
    """The price per unit of a part from a supplier on a date: from a request when it was
    ordered, or a quote someone recorded. Rows are never edited."""

    __tablename__ = "item_prices"
    __table_args__ = (
        CheckConstraint("unit_price > 0", name="ck_item_prices_price"),
        CheckConstraint(_in("source", PRICE_SOURCES), name="ck_item_prices_source"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    item_id: Mapped[int] = mapped_column(ForeignKey("items.id"), index=True)
    unit_price: Mapped[float] = mapped_column(Float)
    effective_date: Mapped[date] = mapped_column(Date, index=True)
    source: Mapped[str] = mapped_column(String(8))
    note: Mapped[str | None] = mapped_column(String(300), nullable=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"))
    created_at: Mapped[datetime] = mapped_column(IstDateTime)


class BatchScrap(Base):
    """Parts of a batch that were wasted, with why. They come out of what the batch consumed, so
    stock does not move again."""

    __tablename__ = "batch_scrap"
    __table_args__ = (
        CheckConstraint("qty > 0", name="ck_batch_scrap_qty"),
        CheckConstraint(_in("reason", SCRAP_REASONS), name="ck_batch_scrap_reason"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    batch_id: Mapped[int] = mapped_column(ForeignKey("batches.id"), index=True)
    item_id: Mapped[int] = mapped_column(ForeignKey("items.id"), index=True)
    qty: Mapped[int] = mapped_column(Integer)
    reason: Mapped[str] = mapped_column(String(14))
    note: Mapped[str | None] = mapped_column(String(300), nullable=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"))
    created_at: Mapped[datetime] = mapped_column(IstDateTime, index=True)


class Order(Base):
    __tablename__ = "orders"
    __table_args__ = (
        CheckConstraint(_in("status", ORDER_STATUSES), name="ck_orders_status"),
        CheckConstraint("qty > 0", name="ck_orders_qty"),
        UniqueConstraint("batch_id", name="uq_orders_batch"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    number: Mapped[str] = mapped_column(String(20), unique=True)
    customer: Mapped[str] = mapped_column(String(160))
    product_id: Mapped[int] = mapped_column(ForeignKey("products.id"))
    qty: Mapped[int] = mapped_column(Integer)
    due_date: Mapped[date] = mapped_column(Date)
    status: Mapped[str] = mapped_column(String(12))
    batch_id: Mapped[int | None] = mapped_column(ForeignKey("batches.id"), nullable=True)
    created_by: Mapped[int] = mapped_column(ForeignKey("users.id"))
    created_at: Mapped[datetime] = mapped_column(IstDateTime)


class OrderEvent(Base):
    __tablename__ = "order_events"
    __table_args__ = (CheckConstraint(_in("status", ORDER_STATUSES), name="ck_order_events"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    order_id: Mapped[int] = mapped_column(ForeignKey("orders.id"), index=True)
    status: Mapped[str] = mapped_column(String(12))
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"))
    created_at: Mapped[datetime] = mapped_column(IstDateTime)


class OrderRequest(Base):
    __tablename__ = "order_requests"

    order_id: Mapped[int] = mapped_column(ForeignKey("orders.id"), primary_key=True)
    request_id: Mapped[int] = mapped_column(ForeignKey("requests.id"), primary_key=True)


class ProductForecast(Base):
    """How many units of a finished assembly are forecast for a month (the first day)."""

    __tablename__ = "product_forecasts"
    __table_args__ = (
        UniqueConstraint("product_id", "month", name="uq_product_forecasts"),
        CheckConstraint("qty >= 0", name="ck_product_forecasts_qty"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    product_id: Mapped[int] = mapped_column(ForeignKey("products.id"), index=True)
    month: Mapped[date] = mapped_column(Date)
    qty: Mapped[int] = mapped_column(Integer)


class ItemForecast(Base):
    """A forecast entered directly on a part (for example a plastic part) for a month."""

    __tablename__ = "item_forecasts"
    __table_args__ = (
        UniqueConstraint("item_id", "month", name="uq_item_forecasts"),
        CheckConstraint("qty >= 0", name="ck_item_forecasts_qty"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    item_id: Mapped[int] = mapped_column(ForeignKey("items.id"), index=True)
    month: Mapped[date] = mapped_column(Date)
    qty: Mapped[int] = mapped_column(Integer)


class Notification(Base):
    __tablename__ = "notifications"
    __table_args__ = (
        CheckConstraint(_in("type", NOTIFICATION_TYPES), name="ck_notifications_type"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"), index=True)
    type: Mapped[str] = mapped_column(String(20))
    message: Mapped[str] = mapped_column(String(300))
    ref_type: Mapped[str | None] = mapped_column(String(12), nullable=True)
    ref_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    read: Mapped[bool] = mapped_column(Boolean, default=False)
    created_at: Mapped[datetime] = mapped_column(IstDateTime)


class ItemAlertState(Base):
    """The last alert state per item, so Low and Out alerts fire once per transition."""

    __tablename__ = "item_alert_state"
    __table_args__ = (CheckConstraint(_in("state", ALERT_STATES), name="ck_alert_state"),)

    item_id: Mapped[int] = mapped_column(ForeignKey("items.id"), primary_key=True)
    state: Mapped[str] = mapped_column(String(4))
    updated_at: Mapped[datetime] = mapped_column(IstDateTime)


class ItemMinLevelChange(Base):
    """Every edit of an item's min level: old and new value, why, who and when."""

    __tablename__ = "item_min_level_changes"
    __table_args__ = (
        CheckConstraint("old_level >= 0 AND new_level >= 0", name="ck_min_level_changes_range"),
        CheckConstraint("old_level <> new_level", name="ck_min_level_changes_differ"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    item_id: Mapped[int] = mapped_column(ForeignKey("items.id"), index=True)
    old_level: Mapped[int] = mapped_column(Integer)
    new_level: Mapped[int] = mapped_column(Integer)
    reason: Mapped[str] = mapped_column(String(300))
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"))
    created_at: Mapped[datetime] = mapped_column(IstDateTime)


class Proposal(Base):
    """A draft request the order shortfall agent prepared. Nothing is raised until a person
    approves it."""

    __tablename__ = "proposals"
    __table_args__ = (
        CheckConstraint(_in("status", PROPOSAL_STATUSES), name="ck_proposals_status"),
        # one pending proposal per order, so a repeated trigger never makes a duplicate
        Index("uq_proposals_pending_order", "order_id", unique=True,
              sqlite_where=text("status = 'pending'")),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    number: Mapped[str] = mapped_column(String(20), unique=True)
    order_id: Mapped[int] = mapped_column(ForeignKey("orders.id"), index=True)
    status: Mapped[str] = mapped_column(String(12))
    request_id: Mapped[int | None] = mapped_column(ForeignKey("requests.id"), nullable=True)
    created_at: Mapped[datetime] = mapped_column(IstDateTime)


class ProposalLine(Base):
    __tablename__ = "proposal_lines"
    __table_args__ = (UniqueConstraint("proposal_id", "item_id", name="uq_proposal_lines"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    proposal_id: Mapped[int] = mapped_column(ForeignKey("proposals.id"), index=True)
    item_id: Mapped[int] = mapped_column(ForeignKey("items.id"), index=True)
    gross: Mapped[int] = mapped_column(Integer)  # order qty x qty per unit
    available: Mapped[int] = mapped_column(Integer)  # on hand not held for earlier orders
    reserved: Mapped[int] = mapped_column(Integer)  # on hand held for orders due earlier
    incoming: Mapped[int] = mapped_column(Integer)  # open requests not held for earlier orders
    net: Mapped[int] = mapped_column(Integer)  # still short
    proposed_qty: Mapped[int] = mapped_column(Integer)
    final_qty: Mapped[int | None] = mapped_column(Integer, nullable=True)


class ProposalEvent(Base):
    __tablename__ = "proposal_events"
    __table_args__ = (CheckConstraint(_in("status", PROPOSAL_STATUSES),
                                      name="ck_proposal_events"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    proposal_id: Mapped[int] = mapped_column(ForeignKey("proposals.id"), index=True)
    status: Mapped[str] = mapped_column(String(12))
    user_id: Mapped[int | None] = mapped_column(ForeignKey("users.id"), nullable=True)
    note: Mapped[str | None] = mapped_column(String(300), nullable=True)
    created_at: Mapped[datetime] = mapped_column(IstDateTime)


# ---------- purchasing: vendors, RFQs, quotes, awards, purchase orders, receipts ----------


class ItemSupplier(Base):
    """A vendor approved to supply a part. `items.supplier_id` stays as the preferred one."""

    __tablename__ = "item_suppliers"
    __table_args__ = (UniqueConstraint("item_id", "supplier_id", name="uq_item_suppliers"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    item_id: Mapped[int] = mapped_column(ForeignKey("items.id"), index=True)
    supplier_id: Mapped[int] = mapped_column(ForeignKey("suppliers.id"), index=True)
    preferred: Mapped[bool] = mapped_column(Boolean, default=False)
    lead_time_days: Mapped[int | None] = mapped_column(Integer, nullable=True)
    moq: Mapped[int | None] = mapped_column(Integer, nullable=True)
    active: Mapped[bool] = mapped_column(Boolean, default=True)


class Rfq(Base):
    """A request for quotation sent to one vendor for a requisition. Never edited."""

    __tablename__ = "rfqs"
    __table_args__ = (UniqueConstraint("request_id", "supplier_id", name="uq_rfqs"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    request_id: Mapped[int] = mapped_column(ForeignKey("requests.id"), index=True)
    supplier_id: Mapped[int] = mapped_column(ForeignKey("suppliers.id"), index=True)
    sent_by: Mapped[int] = mapped_column(ForeignKey("users.id"))
    sent_at: Mapped[datetime] = mapped_column(IstDateTime)
    reply_by: Mapped[date] = mapped_column(Date)


class Quote(Base):
    """A vendor's answer to an RFQ. A revised quote is a new row; the latest one counts."""

    __tablename__ = "quotes"
    __table_args__ = (
        CheckConstraint(_in("source", QUOTE_SOURCES), name="ck_quotes_source"),
        CheckConstraint("moq IS NULL OR moq > 0", name="ck_quotes_moq"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    rfq_id: Mapped[int] = mapped_column(ForeignKey("rfqs.id"), index=True)
    received_at: Mapped[datetime] = mapped_column(IstDateTime)
    declined: Mapped[bool] = mapped_column(Boolean, default=False)
    currency: Mapped[str] = mapped_column(String(3), default="INR")
    moq: Mapped[int | None] = mapped_column(Integer, nullable=True)
    payment_terms: Mapped[str | None] = mapped_column(String(120), nullable=True)
    valid_until: Mapped[date | None] = mapped_column(Date, nullable=True)
    # freight for the whole quote, and tax as a percentage of the goods
    freight: Mapped[float] = mapped_column(Float, default=0, server_default=text("0"))
    tax_pct: Mapped[float] = mapped_column(Float, default=0, server_default=text("0"))
    source: Mapped[str] = mapped_column(String(8), default="typed")
    raw_text: Mapped[str | None] = mapped_column(Text, nullable=True)
    note: Mapped[str | None] = mapped_column(String(300), nullable=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"))


class QuoteLine(Base):
    __tablename__ = "quote_lines"
    __table_args__ = (
        UniqueConstraint("quote_id", "request_line_id", name="uq_quote_lines"),
        CheckConstraint("unit_price > 0", name="ck_quote_lines_price"),
        CheckConstraint("qty_offered > 0", name="ck_quote_lines_qty"),
        CheckConstraint("lead_time_days >= 0", name="ck_quote_lines_lead"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    quote_id: Mapped[int] = mapped_column(ForeignKey("quotes.id"), index=True)
    request_line_id: Mapped[int] = mapped_column(ForeignKey("request_lines.id"), index=True)
    unit_price: Mapped[float] = mapped_column(Float)
    qty_offered: Mapped[int] = mapped_column(Integer)
    lead_time_days: Mapped[int] = mapped_column(Integer)


class Award(Base):
    """The buyer's choice of vendor for each part of a requisition, submitted for approval.
    A rejected award is followed by a new one; the latest award counts."""

    __tablename__ = "awards"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    request_id: Mapped[int] = mapped_column(ForeignKey("requests.id"), index=True)
    submitted_by: Mapped[int] = mapped_column(ForeignKey("users.id"))
    submitted_at: Mapped[datetime] = mapped_column(IstDateTime)
    reason: Mapped[str | None] = mapped_column(String(300), nullable=True)


class AwardLine(Base):
    __tablename__ = "award_lines"
    __table_args__ = (
        # one part may be split, but a vendor appears once for it
        UniqueConstraint("award_id", "request_line_id", "supplier_id", name="uq_award_split"),
        CheckConstraint("qty > 0", name="ck_award_lines_qty"),
        CheckConstraint("unit_price > 0", name="ck_award_lines_price"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    award_id: Mapped[int] = mapped_column(ForeignKey("awards.id"), index=True)
    request_line_id: Mapped[int] = mapped_column(ForeignKey("request_lines.id"), index=True)
    quote_line_id: Mapped[int] = mapped_column(ForeignKey("quote_lines.id"))
    supplier_id: Mapped[int] = mapped_column(ForeignKey("suppliers.id"))
    qty: Mapped[int] = mapped_column(Integer)
    unit_price: Mapped[float] = mapped_column(Float)


class AwardDecision(Base):
    """The Purchase Manager's answer to an award. Never edited."""

    __tablename__ = "award_decisions"
    __table_args__ = (CheckConstraint(_in("decision", AWARD_DECISIONS),
                                      name="ck_award_decisions"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    award_id: Mapped[int] = mapped_column(ForeignKey("awards.id"), index=True)
    decision: Mapped[str] = mapped_column(String(10))
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"))
    note: Mapped[str | None] = mapped_column(String(300), nullable=True)
    created_at: Mapped[datetime] = mapped_column(IstDateTime)


class PurchaseOrder(Base):
    """One PO per vendor, issued from an approved award. Never edited."""

    __tablename__ = "purchase_orders"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    number: Mapped[str] = mapped_column(String(20), unique=True)
    request_id: Mapped[int] = mapped_column(ForeignKey("requests.id"), index=True)
    award_id: Mapped[int] = mapped_column(ForeignKey("awards.id"))
    supplier_id: Mapped[int] = mapped_column(ForeignKey("suppliers.id"), index=True)
    issued_by: Mapped[int] = mapped_column(ForeignKey("users.id"))
    issued_at: Mapped[datetime] = mapped_column(IstDateTime)
    promised_date: Mapped[date] = mapped_column(Date)
    payment_terms: Mapped[str | None] = mapped_column(String(120), nullable=True)


class PoLine(Base):
    __tablename__ = "po_lines"
    __table_args__ = (
        CheckConstraint("qty > 0", name="ck_po_lines_qty"),
        CheckConstraint("unit_price > 0", name="ck_po_lines_price"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    po_id: Mapped[int] = mapped_column(ForeignKey("purchase_orders.id"), index=True)
    request_line_id: Mapped[int] = mapped_column(ForeignKey("request_lines.id"), index=True)
    item_id: Mapped[int] = mapped_column(ForeignKey("items.id"), index=True)
    qty: Mapped[int] = mapped_column(Integer)
    unit_price: Mapped[float] = mapped_column(Float)
    promised_date: Mapped[date] = mapped_column(Date)


class GoodsReceipt(Base):
    """Goods that arrived against a PO line. Accepted goes into stock; rejected does not."""

    __tablename__ = "goods_receipts"
    __table_args__ = (
        CheckConstraint("qty_accepted >= 0 AND qty_rejected >= 0", name="ck_goods_receipts_qty"),
        CheckConstraint("qty_accepted + qty_rejected > 0", name="ck_goods_receipts_some"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    po_line_id: Mapped[int] = mapped_column(ForeignKey("po_lines.id"), index=True)
    qty_accepted: Mapped[int] = mapped_column(Integer)
    qty_rejected: Mapped[int] = mapped_column(Integer, default=0)
    reject_reason: Mapped[str | None] = mapped_column(String(20), nullable=True)
    note: Mapped[str | None] = mapped_column(String(300), nullable=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"))
    created_at: Mapped[datetime] = mapped_column(IstDateTime, index=True)


class PoClosure(Base):
    """A PO closed short by a person, with the reason. Never edited."""

    __tablename__ = "po_closures"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    po_id: Mapped[int] = mapped_column(ForeignKey("purchase_orders.id"), unique=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"))
    reason: Mapped[str] = mapped_column(String(300))
    created_at: Mapped[datetime] = mapped_column(IstDateTime)


class AgentRun(Base):
    """One run of a purchasing agent: who asked, what it produced. Never edited."""

    __tablename__ = "agent_runs"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    agent: Mapped[str] = mapped_column(String(20), index=True)
    request_id: Mapped[int | None] = mapped_column(ForeignKey("requests.id"), nullable=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"))
    ok: Mapped[bool] = mapped_column(Boolean)
    summary: Mapped[str] = mapped_column(String(300))
    output: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(IstDateTime, index=True)


# ---------- why a requisition was raised, who checked the need, how urgent it is ----------


class RequestReason(Base):
    """One order or batch that needed a requisition line, as it stood when raised."""

    __tablename__ = "request_reasons"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    request_line_id: Mapped[int] = mapped_column(ForeignKey("request_lines.id"), index=True)
    kind: Mapped[str] = mapped_column(String(8))
    ref: Mapped[str] = mapped_column(String(20))
    customer: Mapped[str] = mapped_column(String(160))
    product: Mapped[str] = mapped_column(String(160))
    due_date: Mapped[date | None] = mapped_column(Date, nullable=True)
    needed: Mapped[int] = mapped_column(Integer)
    from_stock: Mapped[int] = mapped_column(Integer)
    from_on_order: Mapped[int] = mapped_column(Integer)
    short: Mapped[int] = mapped_column(Integer)


class RequestSnapshot(Base):
    """The stock figures behind a requisition line when it was raised."""

    __tablename__ = "request_snapshots"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    request_line_id: Mapped[int] = mapped_column(ForeignKey("request_lines.id"), unique=True)
    on_hand: Mapped[int] = mapped_column(Integer)
    on_order: Mapped[int] = mapped_column(Integer)
    min_level: Mapped[int] = mapped_column(Integer)
    short_for_orders: Mapped[int] = mapped_column(Integer)
    min_top_up: Mapped[int] = mapped_column(Integer)
    suggested_qty: Mapped[int] = mapped_column(Integer)
    short_date: Mapped[date | None] = mapped_column(Date, nullable=True)


class NeedCheck(Base):
    """The buyer's check that a requisition is really needed. Never edited."""

    __tablename__ = "need_checks"
    __table_args__ = (CheckConstraint("decision IN ('verified', 'sent_back')",
                                      name="ck_need_checks"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    request_id: Mapped[int] = mapped_column(ForeignKey("requests.id"), index=True)
    decision: Mapped[str] = mapped_column(String(10))
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"))
    note: Mapped[str | None] = mapped_column(String(300), nullable=True)
    created_at: Mapped[datetime] = mapped_column(IstDateTime)


class RequestPriority(Base):
    """How urgent a requisition is, and why. The latest row counts. Never edited."""

    __tablename__ = "request_priorities"
    __table_args__ = (CheckConstraint("level IN ('normal', 'urgent', 'line_stop')",
                                      name="ck_request_priorities"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    request_id: Mapped[int] = mapped_column(ForeignKey("requests.id"), index=True)
    level: Mapped[str] = mapped_column(String(10))
    reason: Mapped[str] = mapped_column(String(300))
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"))
    created_at: Mapped[datetime] = mapped_column(IstDateTime)


class SalesHistory(Base):
    """What a customer ordered in a past month, brought over from earlier records. The demand
    forecast learns from it. Never edited."""

    __tablename__ = "sales_history"
    __table_args__ = (CheckConstraint("qty > 0", name="ck_sales_history_qty"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    month: Mapped[date] = mapped_column(Date, index=True)
    customer: Mapped[str] = mapped_column(String(160))
    product_id: Mapped[int] = mapped_column(ForeignKey("products.id"), index=True)
    qty: Mapped[int] = mapped_column(Integer)


class RfqDispatch(Base):
    """A person's word that they sent the request for quotation from their own mail."""

    __tablename__ = "rfq_dispatches"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    rfq_id: Mapped[int] = mapped_column(ForeignKey("rfqs.id"), unique=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"))
    created_at: Mapped[datetime] = mapped_column(IstDateTime)


class NegotiationRound(Base):
    """One counter-offer to a vendor: what is asked and the letter. Never edited."""

    __tablename__ = "negotiation_rounds"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    rfq_id: Mapped[int] = mapped_column(ForeignKey("rfqs.id"), index=True)
    quote_id: Mapped[int] = mapped_column(ForeignKey("quotes.id"))  # the quote it answers
    asks: Mapped[str] = mapped_column(Text)
    subject: Mapped[str] = mapped_column(String(200))
    body: Mapped[str] = mapped_column(Text)
    written_by: Mapped[str] = mapped_column(String(8))  # "model" or "template"
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"))
    created_at: Mapped[datetime] = mapped_column(IstDateTime)


class NegotiationSent(Base):
    __tablename__ = "negotiation_sent"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    round_id: Mapped[int] = mapped_column(ForeignKey("negotiation_rounds.id"), unique=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"))
    created_at: Mapped[datetime] = mapped_column(IstDateTime)


class Dispatch(Base):
    """A lot of a finished order that left for the customer. Never edited."""

    __tablename__ = "dispatches"
    __table_args__ = (CheckConstraint("qty > 0", name="ck_dispatches_qty"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    order_id: Mapped[int] = mapped_column(ForeignKey("orders.id"), index=True)
    qty: Mapped[int] = mapped_column(Integer)
    dispatched_on: Mapped[date] = mapped_column(Date)
    transporter: Mapped[str] = mapped_column(String(120))
    reference: Mapped[str | None] = mapped_column(String(80), nullable=True)
    note: Mapped[str | None] = mapped_column(String(300), nullable=True)
    final: Mapped[bool] = mapped_column(Boolean, default=False)  # closed the order short
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"))
    created_at: Mapped[datetime] = mapped_column(IstDateTime)


class DivisionBudget(Base):
    """The purchase budget set for a division and month. The latest row counts. Never edited."""

    __tablename__ = "division_budgets"
    __table_args__ = (CheckConstraint("amount >= 0", name="ck_division_budgets_amount"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    division: Mapped[str] = mapped_column(String(40))
    month: Mapped[date] = mapped_column(Date, index=True)
    amount: Mapped[float] = mapped_column(Float)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"))
    created_at: Mapped[datetime] = mapped_column(IstDateTime)


class DeliveryConfirmation(Base):
    """A person's record that the customer received a dispatched lot. Never edited."""

    __tablename__ = "delivery_confirmations"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    dispatch_id: Mapped[int] = mapped_column(ForeignKey("dispatches.id"), unique=True)
    delivered_on: Mapped[date] = mapped_column(Date)
    received_by: Mapped[str] = mapped_column(String(120))
    note: Mapped[str | None] = mapped_column(String(300), nullable=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"))
    created_at: Mapped[datetime] = mapped_column(IstDateTime)


class AgreedPrice(Base):
    """What a vendor has agreed to charge for a part, and until when. Never edited."""

    __tablename__ = "agreed_prices"
    __table_args__ = (CheckConstraint("unit_price > 0", name="ck_agreed_prices_price"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    item_id: Mapped[int] = mapped_column(ForeignKey("items.id"), index=True)
    supplier_id: Mapped[int] = mapped_column(ForeignKey("suppliers.id"), index=True)
    unit_price: Mapped[float] = mapped_column(Float)
    lead_time_days: Mapped[int] = mapped_column(Integer)
    moq: Mapped[int | None] = mapped_column(Integer, nullable=True)
    payment_terms: Mapped[str | None] = mapped_column(String(120), nullable=True)
    valid_until: Mapped[date] = mapped_column(Date)
    note: Mapped[str | None] = mapped_column(String(300), nullable=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"))
    created_at: Mapped[datetime] = mapped_column(IstDateTime)


class PoSending(Base):
    """That a purchase order went to the vendor: by the app's email, or by a person."""

    __tablename__ = "po_sendings"
    __table_args__ = (CheckConstraint(_in("method", PO_SEND_METHODS),
                                      name="ck_po_sendings_method"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    po_id: Mapped[int] = mapped_column(ForeignKey("purchase_orders.id"), index=True)
    method: Mapped[str] = mapped_column(String(8))
    sent_to: Mapped[str | None] = mapped_column(String(200), nullable=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"))
    created_at: Mapped[datetime] = mapped_column(IstDateTime)


class PoConfirmation(Base):
    """What the vendor confirmed for one order line: how much in all, and when. The newest
    entry counts. The date first promised stays on the line."""

    __tablename__ = "po_confirmations"
    __table_args__ = (CheckConstraint("qty >= 0", name="ck_po_confirmations_qty"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    po_line_id: Mapped[int] = mapped_column(ForeignKey("po_lines.id"), index=True)
    qty: Mapped[int] = mapped_column(Integer)
    confirmed_date: Mapped[date] = mapped_column(Date)
    reference: Mapped[str | None] = mapped_column(String(80), nullable=True)
    note: Mapped[str | None] = mapped_column(String(300), nullable=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"))
    created_at: Mapped[datetime] = mapped_column(IstDateTime)


class InboxMessage(Base):
    """A message from a vendor, as it was added. Untrusted text. Never edited."""

    __tablename__ = "inbox_messages"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    sender: Mapped[str | None] = mapped_column(String(300), nullable=True)
    subject: Mapped[str | None] = mapped_column(String(300), nullable=True)
    body: Mapped[str] = mapped_column(Text)
    file_name: Mapped[str | None] = mapped_column(String(200), nullable=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"))
    created_at: Mapped[datetime] = mapped_column(IstDateTime)


class InboxReading(Base):
    """What the assistant read in a message: a proposal, after the checks. The newest counts."""

    __tablename__ = "inbox_readings"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    message_id: Mapped[int] = mapped_column(ForeignKey("inbox_messages.id"), index=True)
    kind: Mapped[str] = mapped_column(String(16))
    reading: Mapped[str] = mapped_column(Text)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"))
    created_at: Mapped[datetime] = mapped_column(IstDateTime)


class InboxOutcome(Base):
    """What a person decided about a message. Once only."""

    __tablename__ = "inbox_outcomes"
    __table_args__ = (CheckConstraint(_in("outcome", INBOX_OUTCOMES),
                                      name="ck_inbox_outcomes_outcome"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    message_id: Mapped[int] = mapped_column(ForeignKey("inbox_messages.id"), unique=True)
    outcome: Mapped[str] = mapped_column(String(10))
    summary: Mapped[str] = mapped_column(String(300))
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"))
    created_at: Mapped[datetime] = mapped_column(IstDateTime)


class AutomationSetting(Base):
    """How automatic preparation is set. The newest row counts."""

    __tablename__ = "automation_settings"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    mode: Mapped[str] = mapped_column(String(5))
    paused: Mapped[bool] = mapped_column(Boolean, default=False)
    reply_days: Mapped[int] = mapped_column(Integer)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"))
    created_at: Mapped[datetime] = mapped_column(IstDateTime)


class SupplierDraft(Base):
    """A message written for one vendor, not yet sent. A change is a new row; the newest for a
    requisition and vendor counts. `user_id` is empty when the app wrote it."""

    __tablename__ = "supplier_drafts"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    request_id: Mapped[int] = mapped_column(ForeignKey("requests.id"), index=True)
    supplier_id: Mapped[int] = mapped_column(ForeignKey("suppliers.id"))
    subject: Mapped[str] = mapped_column(String(200))
    body: Mapped[str] = mapped_column(Text)
    reply_by: Mapped[date] = mapped_column(Date)
    why: Mapped[str] = mapped_column(String(300))
    origin: Mapped[str] = mapped_column(String(8))  # "ai" or "standard"
    # what the message is: enquiry, counter, reminder, followup or po
    kind: Mapped[str] = mapped_column(String(10), default="enquiry",
                                      server_default=text("'enquiry'"))
    ref_id: Mapped[int | None] = mapped_column(Integer, nullable=True)  # the RFQ or the PO
    tag: Mapped[str] = mapped_column(String(40), default="", server_default=text("''"))
    asks: Mapped[str | None] = mapped_column(Text, nullable=True)  # counter-offer prices
    user_id: Mapped[int | None] = mapped_column(ForeignKey("users.id"), nullable=True)
    created_at: Mapped[datetime] = mapped_column(IstDateTime)


class DraftDecision(Base):
    """A person confirmed the exact text of a draft, or left that vendor out."""

    __tablename__ = "draft_decisions"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    draft_id: Mapped[int] = mapped_column(ForeignKey("supplier_drafts.id"), index=True)
    decision: Mapped[str] = mapped_column(String(10))
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"))
    created_at: Mapped[datetime] = mapped_column(IstDateTime)


class OfferSuggestion(Base):
    """The offer suggested once the replies were in. `signature` names those replies."""

    __tablename__ = "offer_suggestions"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    request_id: Mapped[int] = mapped_column(ForeignKey("requests.id"), index=True)
    supplier_id: Mapped[int] = mapped_column(ForeignKey("suppliers.id"))
    signature: Mapped[str] = mapped_column(String(20))
    reason: Mapped[str] = mapped_column(String(800))
    origin: Mapped[str] = mapped_column(String(8))
    created_at: Mapped[datetime] = mapped_column(IstDateTime)


class PoChange(Base):
    """A change to, or cancellation of, a purchase order that Procurement asks for."""

    __tablename__ = "po_changes"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    po_id: Mapped[int] = mapped_column(ForeignKey("purchase_orders.id"), index=True)
    kind: Mapped[str] = mapped_column(String(8))
    detail: Mapped[str] = mapped_column(String(300))
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"))
    created_at: Mapped[datetime] = mapped_column(IstDateTime)


class PoChangeDecision(Base):
    __tablename__ = "po_change_decisions"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    change_id: Mapped[int] = mapped_column(ForeignKey("po_changes.id"), unique=True)
    decision: Mapped[str] = mapped_column(String(8))
    note: Mapped[str | None] = mapped_column(String(300), nullable=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"))
    created_at: Mapped[datetime] = mapped_column(IstDateTime)


class OrderDateChange(Base):
    """A customer order's due date moved, by whom and why. The order holds the date in force."""

    __tablename__ = "order_date_changes"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    order_id: Mapped[int] = mapped_column(ForeignKey("orders.id"), index=True)
    old_date: Mapped[date] = mapped_column(Date)
    new_date: Mapped[date] = mapped_column(Date)
    reason: Mapped[str] = mapped_column(String(300))
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"))
    created_at: Mapped[datetime] = mapped_column(IstDateTime)


class PartSpec(Base):
    """One specification of a part. The newest row for a name counts; `active` False removes
    it. `rule` says how a candidate's value is compared."""

    __tablename__ = "part_specs"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    item_id: Mapped[int] = mapped_column(ForeignKey("items.id"), index=True)
    name: Mapped[str] = mapped_column(String(60))
    value: Mapped[str] = mapped_column(String(80))
    unit: Mapped[str | None] = mapped_column(String(20), nullable=True)
    mandatory: Mapped[bool] = mapped_column(Boolean, default=True)
    rule: Mapped[str] = mapped_column(String(10), default="same")
    active: Mapped[bool] = mapped_column(Boolean, default=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"))
    created_at: Mapped[datetime] = mapped_column(IstDateTime)


class PartDocument(Base):
    """The text of a datasheet or drawing note for a part."""

    __tablename__ = "part_documents"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    item_id: Mapped[int] = mapped_column(ForeignKey("items.id"), index=True)
    title: Mapped[str] = mapped_column(String(160))
    text: Mapped[str] = mapped_column(Text)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"))
    created_at: Mapped[datetime] = mapped_column(IstDateTime)


class Alternative(Base):
    """A part proposed in place of another, for one product. Usable only once Engineering and
    Quality have both approved it. `user_id` is empty when the app proposed it."""

    __tablename__ = "alternatives"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    item_id: Mapped[int] = mapped_column(ForeignKey("items.id"), index=True)
    alternative_id: Mapped[int] = mapped_column(ForeignKey("items.id"))
    product_id: Mapped[int] = mapped_column(ForeignKey("products.id"))
    conditions: Mapped[str | None] = mapped_column(String(300), nullable=True)
    valid_until: Mapped[date | None] = mapped_column(Date, nullable=True)
    user_id: Mapped[int | None] = mapped_column(ForeignKey("users.id"), nullable=True)
    created_at: Mapped[datetime] = mapped_column(IstDateTime)


class AlternativeDecision(Base):
    __tablename__ = "alternative_decisions"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    ref: Mapped[int] = mapped_column(ForeignKey("alternatives.id"), index=True)
    side: Mapped[str] = mapped_column(String(12))
    decision: Mapped[str] = mapped_column(String(10))
    note: Mapped[str | None] = mapped_column(String(300), nullable=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"))
    created_at: Mapped[datetime] = mapped_column(IstDateTime)


class SubstitutionUse(Base):
    """A customer order using an alternative. The newest row per order and part counts."""

    __tablename__ = "substitution_uses"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    order_id: Mapped[int] = mapped_column(ForeignKey("orders.id"), index=True)
    item_id: Mapped[int] = mapped_column(ForeignKey("items.id"))
    ref: Mapped[int] = mapped_column(ForeignKey("alternatives.id"))
    active: Mapped[bool] = mapped_column(Boolean, default=True)
    user_id: Mapped[int | None] = mapped_column(ForeignKey("users.id"), nullable=True)
    created_at: Mapped[datetime] = mapped_column(IstDateTime)


class MarketNotice(Base):
    """A real notice or report, as its source gave it, about one watched material. `quote` is
    copied from the source. How far it is verified is worked out, never stored."""

    __tablename__ = "market_notices"
    __table_args__ = (UniqueConstraint("url", "material", name="uq_market_notices"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    url: Mapped[str] = mapped_column(String(600))
    source: Mapped[str] = mapped_column(String(30))
    publisher: Mapped[str] = mapped_column(String(120))
    official: Mapped[bool] = mapped_column(Boolean)
    jurisdiction: Mapped[str] = mapped_column(String(40))
    title: Mapped[str] = mapped_column(String(400))
    published: Mapped[date] = mapped_column(Date)
    quote: Mapped[str] = mapped_column(String(320))
    evidence: Mapped[str] = mapped_column(String(10))  # "text" or "headline"
    material: Mapped[str] = mapped_column(String(40))
    risk: Mapped[str] = mapped_column(String(30))
    forecast: Mapped[bool] = mapped_column(Boolean)
    summary: Mapped[str | None] = mapped_column(String(300), nullable=True)  # AI wording
    fetched_at: Mapped[datetime] = mapped_column(IstDateTime)


class MarketCheck(Base):
    """One run over the sources: what was kept, and which sources failed and why."""

    __tablename__ = "market_checks"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    started_at: Mapped[datetime] = mapped_column(IstDateTime)
    kept: Mapped[int] = mapped_column(Integer)
    results: Mapped[str] = mapped_column(Text)
    user_id: Mapped[int | None] = mapped_column(ForeignKey("users.id"), nullable=True)


class MarketReview(Base):
    __tablename__ = "market_reviews"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    notice_id: Mapped[int] = mapped_column(ForeignKey("market_notices.id"), index=True)
    decision: Mapped[str] = mapped_column(String(10))
    note: Mapped[str | None] = mapped_column(String(300), nullable=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"))
    created_at: Mapped[datetime] = mapped_column(IstDateTime)


class MaterialMatch(Base):
    """A person's word on what a watched part is made of. The newest row counts."""

    __tablename__ = "material_matches"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    item_id: Mapped[int] = mapped_column(ForeignKey("items.id"), index=True)
    material: Mapped[str] = mapped_column(String(40))
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"))
    created_at: Mapped[datetime] = mapped_column(IstDateTime)
