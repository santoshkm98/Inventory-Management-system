"""The seed builds a consistent, fully synthetic database with real history."""

from __future__ import annotations

from collections import Counter, defaultdict
from datetime import UTC, date, datetime, timedelta

import pytest
from sqlalchemy import select

from app import db, models, security
from app import seed as seed_module
from app.services import stock
from tests.conftest import FIXED_NOW, PASSWORDS

ROLES = {"admin", "purchase_manager", "store_manager", "production", "procurement",
         "viewer"}
DIVISIONS = {"Plastic Parts", "Kit Assembly", "AF9 Accessories Assembly", "RHD / RHE Assembly"}
BANNED_TERMS = [
    "transparent protection", "af9", "rhd", "rhe", "xt5", "xt6", "abb", "elvee", "laxmi",
    "press comp", "arce", "santosh", "plastic parts", "kit assembly", "ca5", "ca4",
]


def all_rows(model):
    with db.new_session() as session:
        return list(session.scalars(select(model)))


# ---------- users and credentials ----------


def test_credentials_cover_every_role_with_example_emails(seeded):
    assert {c.role for c in seeded} == ROLES
    assert len(seeded) == 5
    assert all(c.email.endswith("@example.test") for c in seeded)


def test_printed_credentials_match_the_stored_users(seeded):
    stored = {u.email: u for u in all_rows(models.User)}
    assert set(stored) == {c.email for c in seeded}
    for cred in seeded:
        user = stored[cred.email]
        assert (user.name, user.role, user.active) == (cred.name, cred.role, True)
        assert security.verify_password(cred.password, user.password_hash)


def test_passwords_are_not_stored_in_clear(seeded, env):
    for cred in seeded:
        assert cred.password not in {u.password_hash for u in all_rows(models.User)}
    raw = (env / "test.db").read_bytes()
    for cred in seeded:
        assert cred.password.encode() not in raw


def test_random_passwords_when_none_are_given(empty_db):
    with db.new_session() as session:
        creds = seed_module.seed(session, now=FIXED_NOW)
    passwords = [c.password for c in creds]
    assert len(set(passwords)) == 5
    assert all(len(p) >= 10 for p in passwords)


def test_credentials_text_is_for_the_terminal_and_lists_every_user(seeded):
    text = seed_module.format_credentials(seeded)
    for cred in seeded:
        assert cred.email in text
        assert cred.password in text
    assert "shown once" in text.lower()


def test_seed_refuses_to_run_twice(seeded):
    with db.new_session() as session, pytest.raises(seed_module.SeedError):
        seed_module.seed(session, now=FIXED_NOW, passwords=PASSWORDS)


# ---------- catalogue ----------


def test_catalogue_sizes(seeded):
    items = all_rows(models.Item)
    assert len(items) == 100
    assert Counter(i.division for i in items) == {
        "Plastic Parts": 34, "Kit Assembly": 22, "AF9 Accessories Assembly": 26,
        "RHD / RHE Assembly": 18}
    assert len({i.code for i in items}) == 100
    assert len(all_rows(models.Supplier)) == 8
    assert len(all_rows(models.Product)) == 12
    assert {p.division for p in all_rows(models.Product)} == DIVISIONS


def test_every_item_belongs_to_exactly_one_product_of_its_division(seeded):
    items = {i.id: i for i in all_rows(models.Item)}
    products = {p.id: p for p in all_rows(models.Product)}
    owners = defaultdict(list)
    for link in all_rows(models.ProductItem):
        assert link.qty_per_unit >= 1
        owners[link.item_id].append(link.product_id)
        assert products[link.product_id].division == items[link.item_id].division
    assert set(owners) == set(items)
    assert all(len(v) == 1 for v in owners.values())


def test_all_data_is_synthetic_with_no_client_terms(seeded):
    texts = []
    for model, fields in [(models.Item, ["name", "code"]), (models.Supplier, ["name"]),
                          (models.Product, ["name", "code"]), (models.Order, ["customer"]),
                          (models.User, ["name", "email"])]:
        for row in all_rows(model):
            texts.extend(str(getattr(row, f)).lower() for f in fields)
    joined = " | ".join(texts)
    for term in BANNED_TERMS:
        assert term not in joined, term


def test_every_item_has_one_of_the_four_types(seeded):
    items = all_rows(models.Item)
    assert {i.kind for i in items} <= {"finished_good", "sub_assembly", "raw_material",
                                      "consumable"}
    assert {i.kind for i in items if i.division == "Plastic Parts"} == {"finished_good"}


def test_the_forecast_covers_six_months_around_today_for_every_assembly(seeded):
    from datetime import date

    expected = [date(2026, 9, 1), date(2026, 10, 1), date(2026, 11, 1), date(2026, 12, 1),
                date(2027, 1, 1), date(2027, 2, 1)]
    rows = all_rows(models.ProductForecast)
    assert sorted({r.month for r in rows}) == expected
    products = {p.id for p in all_rows(models.Product)}
    per_product = defaultdict(set)
    for row in rows:
        assert row.qty > 0
        per_product[row.product_id].add(row.month)
    assert set(per_product) == products
    assert all(len(months) == 6 for months in per_product.values())


# ---------- ledger and stock ----------


def test_no_item_ever_has_a_negative_balance(seeded):
    with db.new_session() as session:
        rows = session.execute(
            select(models.StockLedger.item_id, models.StockLedger.qty)
            .order_by(models.StockLedger.created_at, models.StockLedger.id)
        ).all()
    running = defaultdict(int)
    for item_id, qty in rows:
        running[item_id] += qty
        assert running[item_id] >= 0


def test_status_mix_gives_the_demo_a_story(seeded):
    with db.new_session() as session:
        on_hand = stock.on_hand_by_item(session)
        items = list(session.scalars(select(models.Item)))
    status = Counter(stock.item_status(on_hand.get(i.id, 0), i.min_level) for i in items)
    assert 5 <= status["out"] <= 15
    assert 20 <= status["low"] <= 45
    assert status["ok"] >= 45


def test_alert_state_matches_the_computed_status(seeded):
    with db.new_session() as session:
        on_hand = stock.on_hand_by_item(session)
        items = {i.id: i for i in session.scalars(select(models.Item))}
        states = {s.item_id: s for s in session.scalars(select(models.ItemAlertState))}
    assert set(states) == set(items)
    for item_id, item in items.items():
        expected = stock.item_status(on_hand.get(item_id, 0), item.min_level)
        assert states[item_id].state == expected
        assert states[item_id].updated_at <= FIXED_NOW


def test_some_items_are_running_out_soon(seeded):
    window_start = FIXED_NOW - timedelta(days=30)
    with db.new_session() as session:
        on_hand = stock.on_hand_by_item(session)
        issued = defaultdict(int)
        for item_id, qty, created in session.execute(
            select(models.StockLedger.item_id, models.StockLedger.qty,
                   models.StockLedger.created_at).where(models.StockLedger.type == "issue")
        ):
            if created >= window_start:
                issued[item_id] += -qty
    days = [on_hand[i] / (issued[i] / 30) for i in issued if on_hand.get(i, 0) > 0]
    assert 3 <= sum(1 for d in days if d < 14) <= 30
    assert any(d < 7 for d in days)
    assert any(d > 60 for d in days)


def test_every_issue_comes_from_a_started_batch_and_matches_its_items(seeded):
    batches = {b.id: b for b in all_rows(models.Batch)}
    consumed = {(b.batch_id, b.item_id): b.qty_consumed for b in all_rows(models.BatchItem)}
    issues = [r for r in all_rows(models.StockLedger) if r.type == "issue"]
    assert issues
    seen = set()
    for row in issues:
        assert row.reference_type == "batch"
        batch = batches[row.reference_id]
        assert batch.status in ("in_production", "completed")
        assert -row.qty == consumed[(batch.id, row.item_id)]
        assert row.created_at == batch.started_at
        seen.add((batch.id, row.item_id))
    assert seen == set(consumed)


def test_every_receipt_comes_from_a_received_request_line(seeded):
    requests = {r.id: r for r in all_rows(models.Request)}
    lines = {(ln.request_id, ln.item_id): ln.qty for ln in all_rows(models.RequestLine)}
    received_at = {
        e.request_id: e.created_at
        for e in all_rows(models.RequestEvent) if e.status == "received"
    }
    receipts = [r for r in all_rows(models.StockLedger) if r.type == "receipt"]
    assert receipts
    for row in receipts:
        assert row.reference_type == "request"
        request = requests[row.reference_id]
        assert request.status == "received"
        assert lines[(request.id, row.item_id)] == row.qty
        assert received_at[request.id] == row.created_at


def test_opening_and_ledger_movements_are_only_the_allowed_types(seeded):
    types = Counter(r.type for r in all_rows(models.StockLedger))
    assert set(types) <= {"opening", "receipt", "issue", "adjustment"}
    assert types["opening"] >= 80


# ---------- requests ----------


def test_request_numbers_run_in_creation_order(seeded):
    rows = sorted(all_rows(models.Request), key=lambda r: (r.created_at, r.id))
    assert [r.number for r in rows] == [f"REQ-{1001 + i}" for i in range(len(rows))]


def test_request_status_equals_its_last_event_and_history_is_ordered(seeded):
    events = defaultdict(list)
    for e in sorted(all_rows(models.RequestEvent), key=lambda e: (e.created_at, e.id)):
        events[e.request_id].append(e)
    for request in all_rows(models.Request):
        history = events[request.id]
        assert history[0].status == "requested"
        assert history[0].created_at == request.created_at
        assert history[-1].status == request.status
        assert all(e.created_at <= FIXED_NOW for e in history)


def test_requests_cover_every_status_and_both_modes(seeded):
    requests = all_rows(models.Request)
    assert {r.status for r in requests} == {"requested", "ordered", "received", "cancelled"}
    assert {r.source for r in requests} == {"item", "product"}
    for r in requests:
        assert (r.product_id is None) == (r.source == "item")
        assert (r.product_qty is None) == (r.source == "item")
    open_requests = [r for r in requests if r.status in ("requested", "ordered")]
    assert 8 <= len(open_requests) <= 30


# ---------- batches and orders ----------


def test_batches_have_consistent_states_and_dates(seeded):
    batches = all_rows(models.Batch)
    assert {b.status for b in batches} == {"planned", "in_production", "completed"}
    assert len({b.batch_no for b in batches}) == len(batches)
    consumed_batches = {b.batch_id for b in all_rows(models.BatchItem)}
    for b in batches:
        if b.status == "planned":
            assert b.started_at is None and b.completed_at is None
            assert b.id not in consumed_batches
        elif b.status == "in_production":
            assert b.started_at is not None and b.completed_at is None
        else:
            assert b.started_at is not None and b.completed_at is not None
            assert b.completed_at > b.started_at
        assert b.created_at <= (b.started_at or FIXED_NOW) <= FIXED_NOW


def test_orders_match_the_spec_lifecycle(seeded):
    orders = {o.id: o for o in all_rows(models.Order)}
    batches = {b.id: b for b in all_rows(models.Batch)}
    assert Counter(o.status for o in orders.values()) == {
        "received": 7, "in_progress": 3, "ready": 2, "closed": 3}
    assert len({o.number for o in orders.values()}) == 15
    for order in orders.values():
        if order.status == "received":
            assert order.batch_id is None
        else:
            batch = batches[order.batch_id]
            assert (batch.product_id, batch.qty) == (order.product_id, order.qty)
            allowed = ("planned", "in_production") if order.status == "in_progress" \
                else ("completed",)
            assert batch.status in allowed
    batch_ids = [o.batch_id for o in orders.values() if o.batch_id]
    assert len(batch_ids) == len(set(batch_ids))


def test_order_history_ends_in_the_current_status(seeded):
    events = defaultdict(list)
    for e in sorted(all_rows(models.OrderEvent), key=lambda e: (e.created_at, e.id)):
        events[e.order_id].append(e)
    for order in all_rows(models.Order):
        history = events[order.id]
        assert history[0].status == "received"
        assert history[-1].status == order.status
        assert order.created_at == history[0].created_at


def test_linked_requests_are_open_product_requests_for_the_orders_product(seeded):
    orders = {o.id: o for o in all_rows(models.Order)}
    requests = {r.id: r for r in all_rows(models.Request)}
    links = all_rows(models.OrderRequest)
    assert len(links) >= 1
    for link in links:
        order, request = orders[link.order_id], requests[link.request_id]
        assert order.status == "received"
        assert request.source == "product"
        assert (request.product_id, request.product_qty) == (order.product_id, order.qty)
        assert request.status in ("requested", "ordered")


def test_received_orders_show_short_and_ready_to_build_cases(seeded):
    with db.new_session() as session:
        on_hand = stock.on_hand_by_item(session)
        open_qty = defaultdict(int)
        for line in session.scalars(select(models.RequestLine)):
            if session.get(models.Request, line.request_id).status in ("requested", "ordered"):
                open_qty[line.item_id] += line.qty
        per_unit = defaultdict(dict)
        for link in session.scalars(select(models.ProductItem)):
            per_unit[link.product_id][link.item_id] = link.qty_per_unit
        states = []
        for order in session.scalars(select(models.Order).where(models.Order.status == "received")):
            short = any(
                q * order.qty - on_hand.get(i, 0) - open_qty[i] > 0
                for i, q in per_unit[order.product_id].items()
            )
            ready = all(
                on_hand.get(i, 0) >= q * order.qty for i, q in per_unit[order.product_id].items()
            )
            states.append("short" if short else "ready" if ready else "wait")
    assert "short" in states
    assert "ready" in states


def test_extra_demo_orders_cover_every_case_a_person_can_act_on(seeded):
    with db.new_session() as session:
        orders = {o.number: o for o in session.scalars(select(models.Order))}
        linked = {link.order_id for link in session.scalars(select(models.OrderRequest))}
        on_hand = stock.on_hand_by_item(session)
        per_unit = defaultdict(dict)
        for link in session.scalars(select(models.ProductItem)):
            per_unit[link.product_id][link.item_id] = link.qty_per_unit
        open_qty = defaultdict(int)
        for line in session.scalars(select(models.RequestLine)):
            if session.get(models.Request, line.request_id).status in ("requested", "ordered"):
                open_qty[line.item_id] += line.qty

        def cover(number):
            order = orders[number]
            needs = {i: q * order.qty for i, q in per_unit[order.product_id].items()}
            if any(need > on_hand.get(i, 0) + open_qty[i] for i, need in needs.items()):
                return "short"
            return "ready" if all(on_hand.get(i, 0) >= n for i, n in needs.items()) else "waiting"

        assert cover("ORD-3109") == "short" and orders["ORD-3109"].id not in linked
        assert cover("ORD-3110") == "ready"
        assert cover("ORD-3111") == "waiting" and orders["ORD-3111"].id in linked
        assert cover("ORD-3107") == "short"
        assert {n: orders[n].status for n in ("ORD-3097", "ORD-3098", "ORD-3099")} == {
            "ORD-3097": "closed", "ORD-3098": "ready", "ORD-3099": "in_progress"}
        today = FIXED_NOW.date()
        overdue = {n for n, o in orders.items() if o.status != "closed" and o.due_date < today}
        assert {"ORD-3098", "ORD-3099"} <= overdue
        assert orders["ORD-3097"].due_date < today


# ---------- notifications and times ----------


def test_notifications_are_for_the_right_roles_and_mixed_read_state(seeded):
    users = {u.id: u for u in all_rows(models.User)}
    notes = all_rows(models.Notification)
    assert len(notes) >= 8
    assert {n.type for n in notes} <= {"item_low", "item_out", "request_raised", "request_received"}
    assert {n.read for n in notes} == {True, False}
    for n in notes:
        assert users[n.user_id].role in ("store_manager", "procurement", "production")
        assert n.ref_type in ("item", "request")
        assert n.created_at <= FIXED_NOW


def test_every_timestamp_is_ist_and_not_in_the_future(seeded):
    rows = all_rows(models.StockLedger) + all_rows(models.Request) + all_rows(models.Order)
    rows += all_rows(models.RequestEvent) + all_rows(models.OrderEvent)
    rows += all_rows(models.Notification) + all_rows(models.Batch)
    for row in rows:
        assert row.created_at.utcoffset() == timedelta(hours=5, minutes=30)
        assert row.created_at <= FIXED_NOW


def test_due_dates_are_ist_calendar_days(seeded):
    due = {o.number: o.due_date for o in all_rows(models.Order)}
    assert due["ORD-3108"] == date(2026, 11, 23)
    assert due["ORD-3101"] == date(2026, 11, 14)


def test_due_dates_follow_the_ist_date_near_midnight(empty_db):
    # 20:00 UTC on 17 Nov is 01:30 on 18 Nov in India, so "6 days from today" is 24 Nov.
    with db.new_session() as session:
        seed_module.seed(session, now=datetime(2026, 11, 17, 20, 0, tzinfo=UTC))
    assert {o.number: o.due_date for o in all_rows(models.Order)}["ORD-3108"] == date(2026, 11, 24)


def test_min_level_history_ends_at_each_items_current_level(seeded):
    rows = all_rows(models.ItemMinLevelChange)
    assert len({r.item_id for r in rows}) >= 5
    items = {i.id: i for i in all_rows(models.Item)}
    users = {u.id: u for u in all_rows(models.User)}
    for item_id in {r.item_id for r in rows}:
        mine = sorted((r for r in rows if r.item_id == item_id), key=lambda r: r.created_at)
        assert mine[-1].new_level == items[item_id].min_level
        for earlier, later in zip(mine, mine[1:], strict=False):
            assert later.old_level == earlier.new_level
    for row in rows:
        assert row.old_level != row.new_level
        assert row.reason
        assert users[row.user_id].role in ("store_manager", "admin")
        assert row.created_at.utcoffset() == timedelta(hours=5, minutes=30)
        assert row.created_at <= FIXED_NOW


def test_every_action_names_the_user_who_did_it(seeded):
    user_ids = {u.id for u in all_rows(models.User)}
    for row in all_rows(models.StockLedger):
        assert row.user_id in user_ids
    for row in all_rows(models.RequestEvent) + all_rows(models.OrderEvent):
        assert row.user_id in user_ids


# ---------- repeatability ----------


def snapshot():
    with db.new_session() as session:
        code = {i.id: i.code for i in session.scalars(select(models.Item))}
        ledger = sorted(
            (code[r.item_id], r.type, r.qty, r.created_at.isoformat())
            for r in session.scalars(select(models.StockLedger))
        )
        requests = sorted(
            (r.number, r.status, r.source, r.created_at.isoformat())
            for r in session.scalars(select(models.Request))
        )
        orders = sorted((o.number, o.status, o.qty) for o in session.scalars(select(models.Order)))
        batches = sorted(
            (b.batch_no, b.status, b.qty) for b in session.scalars(select(models.Batch))
        )
    return ledger, requests, orders, batches


def test_same_seed_and_clock_give_identical_data(seeded, tmp_path, monkeypatch):
    first = snapshot()
    monkeypatch.setenv("STORES_DB_PATH", str(tmp_path / "second.db"))
    db.reset_engines()
    db.init_db()
    with db.new_session() as session:
        seed_module.seed(session, now=FIXED_NOW, passwords=PASSWORDS)
    assert snapshot() == first
