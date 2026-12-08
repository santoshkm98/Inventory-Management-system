"""The default demo data: an invented catalogue shaped like the client's Excel files.

Same four divisions, the same kinds of parts (contacts, springs, screws, labels, moulded plastic
parts with customers and raw materials), assemblies that share parts across divisions, and a
monthly forecast. Every name is invented. Nothing is read from any file.
"""

from __future__ import annotations

import collections

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

import tasks
from app import db, models
from app import seed as seed_module
from app.main import create_app
from app.services import stock
from tests.conftest import FIXED_NOW, PASSWORDS, login_headers

AF9 = "AF9 Accessories Assembly"
KIT = "Kit Assembly"
RHD = "RHD / RHE Assembly"
PLASTIC = "Plastic Parts"

BANNED_TERMS = [
    "transparent protection", "xt5", "xt6", "abb", "elvee", "laxmi", "press comp", "arce",
    "santosh", "ca5", "ca4", "cal5", "kuduma", "leebex", "jothi", "balaji", "prasol",
    "makrolon", "arnite", "akulon", "sara polymers", "ashok", "elite labels",
]


@pytest.fixture()
def demo(empty_db):
    with db.new_session() as session:
        seed_module.seed_demo(session, now=FIXED_NOW, passwords=PASSWORDS)


def rows(model):
    with db.new_session() as session:
        return list(session.scalars(select(model)))


# ---------- shape ----------


def test_each_division_has_a_realistic_number_of_parts(demo):
    counts = collections.Counter(i.division for i in rows(models.Item))
    assert counts[AF9] >= 80 and counts[KIT] >= 50 and counts[RHD] >= 40 and counts[PLASTIC] >= 90
    assert sum(counts.values()) >= 250
    assert len({i.code for i in rows(models.Item)}) == sum(counts.values())


def test_all_four_types_exist(demo):
    kinds = collections.Counter(i.kind for i in rows(models.Item))
    assert set(kinds) == {"finished_good", "sub_assembly", "raw_material", "consumable"}
    assert kinds["sub_assembly"] >= 5 and kinds["consumable"] >= 10
    assert all(i.kind == "finished_good" for i in rows(models.Item) if i.division == PLASTIC)


def test_plastic_parts_carry_customer_raw_material_and_moulding_details(demo):
    plastic = [i for i in rows(models.Item) if i.division == PLASTIC]
    for part in plastic:
        assert part.customer and part.raw_material
        assert part.cavity and part.cycle_seconds and part.machine_tonnes
        assert part.shot_weight and part.runner_weight is not None
    assert len({p.customer for p in plastic}) >= 5
    assert len({p.raw_material for p in plastic}) >= 4


def test_handle_parts_say_whether_they_are_imported_or_local(demo):
    origins = collections.Counter(i.origin for i in rows(models.Item) if i.division == RHD)
    assert set(origins) == {"import", "local"}


def test_vendors_include_an_in_house_supplier(demo):
    names = {s.name for s in rows(models.Supplier)}
    assert "In-House" in names
    assert len(names) >= 12


def test_assemblies_have_bills_of_materials_and_share_parts_across_divisions(demo):
    products = {p.id: p for p in rows(models.Product)}
    assert {p.division for p in products.values()} == {AF9, KIT, RHD}
    assert len(products) >= 20
    used_by = collections.defaultdict(set)
    per_product = collections.Counter()
    for link in rows(models.ProductItem):
        used_by[link.item_id].add(products[link.product_id].division)
        per_product[link.product_id] += 1
    assert all(n >= 5 for n in per_product.values())
    assert sum(1 for divisions in used_by.values() if len(divisions) >= 2) >= 20


def test_the_forecast_covers_six_months_for_every_assembly(demo):
    from datetime import date

    months = [date(2026, 9, 1), date(2026, 10, 1), date(2026, 11, 1), date(2026, 12, 1),
              date(2027, 1, 1), date(2027, 2, 1)]
    per_product = collections.defaultdict(dict)
    for row in rows(models.ProductForecast):
        per_product[row.product_id][row.month] = row.qty
    assert set(per_product) == {p.id for p in rows(models.Product)}
    for series in per_product.values():
        assert sorted(series) == months and all(q > 0 for q in series.values())


def test_division_shortage_shares_look_like_a_working_plant(demo):
    with db.new_session() as session:
        held = stock.on_hand_by_item(session)
        share = {}
        for division in (AF9, KIT, RHD, PLASTIC):
            parts = [i for i in session.scalars(select(models.Item)) if i.division == division]
            short = [i for i in parts
                     if stock.item_status(held.get(i.id, 0), i.min_level) != "ok"]
            share[division] = len(short) / len(parts)
    # a working plant: a few parts out and about one in ten low, most in AF9, fewest in plastics
    assert share[AF9] > share[PLASTIC]
    assert 0.05 <= share[AF9] <= 0.25 and share[PLASTIC] <= 0.10


# ---------- consistency ----------


def test_stock_is_consistent(demo):
    balance = collections.defaultdict(int)
    for row in sorted(rows(models.StockLedger), key=lambda r: (r.created_at, r.id)):
        balance[row.item_id] += row.qty
        assert balance[row.item_id] >= 0
    with db.new_session() as session:
        held = stock.on_hand_by_item(session)
        states = {s.item_id: s.state for s in session.scalars(select(models.ItemAlertState))}
        for item in session.scalars(select(models.Item)):
            assert states[item.id] == stock.item_status(held.get(item.id, 0), item.min_level)


def test_the_rest_of_the_demo_is_there(demo):
    # 15 orders in every stage, and 60 more Received orders due over the next six months
    assert len(rows(models.Order)) == 75
    assert len(rows(models.Proposal)) >= 1
    assert {o.status for o in rows(models.Order)} == {"received", "in_progress", "ready", "closed"}
    assert {r.status for r in rows(models.Request)} >= {"requested", "ordered", "received"}
    assert {b.status for b in rows(models.Batch)} == {"planned", "in_production", "completed"}
    assert {u.role for u in rows(models.User)} == {"admin", "store_manager", "production",
                                                    "procurement", "viewer"}
    assert len(rows(models.Notification)) >= 4
    assert rows(models.ItemMinLevelChange)


def test_every_name_is_invented(demo):
    texts = []
    for model, fields in [(models.Item, ["name", "code", "customer", "raw_material"]),
                          (models.Supplier, ["name"]), (models.Product, ["name", "code"]),
                          (models.Order, ["customer"]), (models.User, ["name", "email"])]:
        for row in rows(model):
            texts.extend(str(getattr(row, f) or "").lower() for f in fields)
    joined = " | ".join(texts)
    for term in BANNED_TERMS:
        assert term not in joined, term


def test_the_same_clock_and_seed_give_the_same_data(tmp_path, demo, monkeypatch):
    def snapshot():
        with db.new_session() as session:
            held = stock.on_hand_by_item(session)
            codes = {i.id: i.code for i in session.scalars(select(models.Item))}
            return sorted((codes[i], q) for i, q in held.items())

    first = snapshot()
    monkeypatch.setenv("STORES_DB_PATH", str(tmp_path / "second.db"))
    db.reset_engines()
    db.init_db()
    with db.new_session() as session:
        seed_module.seed_demo(session, now=FIXED_NOW, passwords=PASSWORDS)
    assert snapshot() == first


def test_the_seed_refuses_to_run_twice(demo):
    with db.new_session() as session, pytest.raises(seed_module.SeedError):
        seed_module.seed_demo(session, now=FIXED_NOW, passwords=PASSWORDS)


# ---------- the screens over this data ----------


@pytest.fixture()
def demo_client(demo):
    from app import deps

    app = create_app()
    app.dependency_overrides[deps.get_now] = lambda: FIXED_NOW
    with TestClient(app) as client:
        yield client


def test_common_parts_dashboard_and_forecast_have_something_to_show(demo_client):
    headers = login_headers(demo_client, "viewer")
    common = demo_client.get("/api/common-parts", headers=headers).json()
    assert common["total"] >= 20
    dash = demo_client.get("/api/dashboard", headers=headers).json()
    assert [d["division"] for d in dash["division_health"]] == [AF9, KIT, RHD, PLASTIC]
    assert all(d["parts"] > 0 and d["top_shortages"] for d in dash["division_health"][:3])
    forecast = demo_client.get("/api/forecast", headers=headers).json()
    assert forecast["counts"]["shortage"] > 0 and forecast["counts"]["sufficient"] > 0


# ---------- the command ----------


def test_the_default_seed_command_builds_the_demo_catalogue(env, capsys):
    assert tasks.seed(["--demo"]) == 0
    with db.new_session() as session:
        assert session.query(models.Item).count() >= 250
