"""Data model rules: nothing is deleted, history is append-only, times are UTC."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import select, text
from sqlalchemy.exc import DatabaseError, IntegrityError, StatementError

from app import db, models

NOW = datetime(2026, 11, 17, 9, 0, tzinfo=UTC)  # 14:30 in IST


def make_user_and_item(session):
    user = models.User(
        name="Test User",
        email="test.user@example.test",
        password_hash="x",
        role="store_manager",
        active=True,
    )
    supplier = models.Supplier(name="Test Supplier")
    session.add_all([user, supplier])
    session.flush()
    item = models.Item(
        code="MP-000001",
        name="Test item",
        division="Plastic Parts",
        supplier_id=supplier.id,
        uom="pcs",
        min_level=100,
        kind="raw_material",
    )
    session.add(item)
    session.flush()
    return user, item


def add_ledger_row(session, user, item, qty=10, kind="opening"):
    row = models.StockLedger(
        item_id=item.id,
        type=kind,
        qty=qty,
        reference_type=None,
        reference_id=None,
        reason="Opening stock",
        user_id=user.id,
        created_at=NOW,
    )
    session.add(row)
    session.commit()
    return row


def test_every_table_in_the_spec_exists(empty_db):
    names = set(models.Base.metadata.tables)
    assert names >= {
        "users", "suppliers", "items", "products", "product_items", "stock_ledger",
        "requests", "request_lines", "request_events", "batches", "batch_items",
        "orders", "order_events", "order_requests", "notifications", "item_alert_state",
        "item_min_level_changes", "product_forecasts", "item_forecasts",
    }


def test_computed_values_are_not_stored(empty_db):
    assert "status" not in models.Item.__table__.columns
    assert "on_hand" not in models.Item.__table__.columns
    assert "overdue" not in models.Order.__table__.columns
    assert "stock_cover" not in models.Order.__table__.columns
    assert "days_left" not in models.Item.__table__.columns


def test_ledger_row_cannot_be_edited_through_the_orm(empty_db):
    with db.new_session() as session:
        user, item = make_user_and_item(session)
        row = add_ledger_row(session, user, item)
        row.qty = 11
        with pytest.raises(models.RecordProtectedError):
            session.commit()


def test_ledger_row_cannot_be_edited_with_raw_sql(empty_db):
    with db.new_session() as session:
        user, item = make_user_and_item(session)
        add_ledger_row(session, user, item)
    with db.get_engine().connect() as conn, pytest.raises(DatabaseError):
        conn.execute(text("UPDATE stock_ledger SET qty = 99"))


def test_history_tables_are_append_only(seeded):
    for table in ("stock_ledger", "request_events", "order_events", "item_min_level_changes"):
        with db.get_engine().connect() as conn, pytest.raises(DatabaseError):
            conn.execute(text(f"UPDATE {table} SET id = id + 1000"))


def test_a_min_level_change_cannot_be_edited_through_the_orm(seeded):
    with db.new_session() as session:
        change = session.query(models.ItemMinLevelChange).first()
        change.reason = "Rewritten"
        with pytest.raises(models.RecordProtectedError):
            session.commit()


def test_a_min_level_change_must_actually_change_the_level(empty_db):
    with db.new_session() as session:
        user, item = make_user_and_item(session)
        session.add(models.ItemMinLevelChange(
            item_id=item.id, old_level=5, new_level=5, reason="Same", user_id=user.id,
            created_at=NOW))
        with pytest.raises(IntegrityError):
            session.commit()


def test_nothing_can_be_deleted_with_raw_sql(seeded):
    tables = [name for name in models.Base.metadata.tables]
    assert len(tables) >= 16
    for table in tables:
        with db.get_engine().connect() as conn:
            guarded = conn.execute(text(
                "SELECT count(*) FROM sqlite_master WHERE type = 'trigger' "
                f"AND name = 'no_delete_{table}'")).scalar()
            assert guarded == 1, table
            if conn.execute(text(f"SELECT count(*) FROM {table}")).scalar():
                with pytest.raises(DatabaseError):
                    conn.execute(text(f"DELETE FROM {table}"))


def test_nothing_can_be_deleted_through_the_orm(empty_db):
    with db.new_session() as session:
        _user, item = make_user_and_item(session)
        session.commit()
        session.delete(item)
        with pytest.raises(models.RecordProtectedError):
            session.commit()


def test_unknown_role_is_rejected(empty_db):
    with db.new_session() as session:
        session.add(models.User(name="A", email="a@example.test", password_hash="x",
                                role="boss", active=True))
        with pytest.raises(IntegrityError):
            session.commit()


def test_unknown_division_is_rejected(empty_db):
    with db.new_session() as session:
        _user, item = make_user_and_item(session)
        session.commit()
        item2 = models.Item(code="X-1", name="Bad", division="Nowhere",
                            supplier_id=item.supplier_id, uom="pcs", min_level=1,
                            kind="raw_material")
        session.add(item2)
        with pytest.raises(IntegrityError):
            session.commit()


def test_ledger_row_must_point_at_a_real_item(empty_db):
    with db.new_session() as session:
        user, _item = make_user_and_item(session)
        session.commit()
        session.add(models.StockLedger(item_id=9999, type="receipt", qty=5, user_id=user.id,
                                       created_at=NOW))
        with pytest.raises(IntegrityError):
            session.commit()


def test_unknown_ledger_type_is_rejected(empty_db):
    with db.new_session() as session:
        user, item = make_user_and_item(session)
        session.commit()
        session.add(models.StockLedger(item_id=item.id, type="gift", qty=5, user_id=user.id,
                                       created_at=NOW))
        with pytest.raises(IntegrityError):
            session.commit()


def test_times_come_back_as_ist(empty_db):
    with db.new_session() as session:
        user, item = make_user_and_item(session)
        row = add_ledger_row(session, user, item)
        row_id = row.id
    with db.new_session() as session:
        stored = session.get(models.StockLedger, row_id)
        assert stored.created_at.tzinfo is not None
        assert stored.created_at.utcoffset() == timedelta(hours=5, minutes=30)
        assert stored.created_at == NOW


def test_times_are_stored_as_ist_wall_clock(empty_db):
    with db.new_session() as session:
        user, item = make_user_and_item(session)
        add_ledger_row(session, user, item)
    with db.get_engine().connect() as conn:
        raw = conn.execute(text("SELECT created_at FROM stock_ledger")).scalar_one()
    assert str(raw).startswith("2026-11-17 14:30:00")


def test_a_time_given_in_utc_is_converted_to_ist_on_the_way_in(empty_db):
    with db.new_session() as session:
        user, item = make_user_and_item(session)
        row = add_ledger_row(session, user, item)
        assert row.id is not None
    with db.new_session() as session:
        stored = session.scalars(select(models.StockLedger)).one()
        assert (stored.created_at.hour, stored.created_at.minute) == (14, 30)


def test_naive_times_are_refused(empty_db):
    with db.new_session() as session:
        user, item = make_user_and_item(session)
        session.add(models.StockLedger(item_id=item.id, type="receipt", qty=5, user_id=user.id,
                                       created_at=datetime(2026, 11, 17, 9, 0)))
        with pytest.raises((ValueError, StatementError)):
            session.commit()


def test_item_codes_are_unique(empty_db):
    with db.new_session() as session:
        _user, item = make_user_and_item(session)
        session.commit()
        session.add(models.Item(code=item.code, name="Dup", division="AF9 Accessories Assembly",
                                supplier_id=item.supplier_id, uom="pcs", min_level=1,
                                kind="raw_material"))
        with pytest.raises(IntegrityError):
            session.commit()


def new_item(item, **changes):
    fields = {"code": "X-2", "name": "Other", "division": "Kit Assembly",
              "supplier_id": item.supplier_id, "uom": "pcs", "min_level": 1, "kind": "raw_material"}
    return models.Item(**{**fields, **changes})


@pytest.mark.parametrize("kind", ["finished_good", "sub_assembly", "raw_material", "consumable"])
def test_the_four_item_types_are_accepted(empty_db, kind):
    with db.new_session() as session:
        _user, item = make_user_and_item(session)
        session.add(new_item(item, kind=kind))
        session.commit()


@pytest.mark.parametrize("kind", ["component", "plastic_part", "gadget"])
def test_other_item_types_are_rejected(empty_db, kind):
    with db.new_session() as session:
        _user, item = make_user_and_item(session)
        session.commit()
        session.add(new_item(item, kind=kind))
        with pytest.raises(IntegrityError):
            session.commit()


def test_import_or_local_is_optional_and_checked(empty_db):
    with db.new_session() as session:
        _user, item = make_user_and_item(session)
        session.add(new_item(item, code="X-3", origin="import"))
        session.add(new_item(item, code="X-4", origin="local"))
        session.commit()
        session.add(new_item(item, code="X-5", origin="sea"))
        with pytest.raises(IntegrityError):
            session.commit()


def test_plastic_specs_are_stored_on_the_item(empty_db):
    with db.new_session() as session:
        _user, item = make_user_and_item(session)
        part = new_item(item, code="X-6", customer="Some Customer", raw_material="Clear granules",
                        cavity=2, cycle_seconds=32.5, machine_tonnes=100, shot_weight=4.4,
                        runner_weight=2.2)
        session.add(part)
        session.commit()
        saved = session.query(models.Item).filter_by(code="X-6").one()
        assert (saved.customer, saved.raw_material, saved.cavity, saved.cycle_seconds,
                saved.machine_tonnes, saved.shot_weight, saved.runner_weight) == (
            "Some Customer", "Clear granules", 2, 32.5, 100, 4.4, 2.2)


def make_product(session, item):
    product = models.Product(code="PR-X", name="Test product", division="Kit Assembly")
    session.add(product)
    session.flush()
    return product


def test_a_product_has_one_forecast_per_month(empty_db):
    from datetime import date

    with db.new_session() as session:
        _user, item = make_user_and_item(session)
        product = make_product(session, item)
        session.add(models.ProductForecast(product_id=product.id, month=date(2026, 11, 1), qty=10))
        session.commit()
        session.add(models.ProductForecast(product_id=product.id, month=date(2026, 11, 1), qty=20))
        with pytest.raises(IntegrityError):
            session.commit()


def test_an_item_has_one_forecast_per_month_and_never_a_negative_one(empty_db):
    from datetime import date

    with db.new_session() as session:
        _user, item = make_user_and_item(session)
        session.add(models.ItemForecast(item_id=item.id, month=date(2026, 11, 1), qty=10))
        session.commit()
        session.add(models.ItemForecast(item_id=item.id, month=date(2026, 12, 1), qty=-1))
        with pytest.raises(IntegrityError):
            session.commit()
        session.rollback()
        session.add(models.ItemForecast(item_id=item.id, month=date(2026, 11, 1), qty=5))
        with pytest.raises(IntegrityError):
            session.commit()
