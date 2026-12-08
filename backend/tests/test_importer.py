"""Loading parts, vendors, bills of materials and forecasts from Excel files.

The workbooks here are small and invented (see xl_factory.py). The real files are never used in
tests. The importer finds each layout by its headers, and the division by the file or sheet name.
"""

from __future__ import annotations

import collections
from datetime import date

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

import tasks
from app import db, importer, models
from app import seed as seed_module
from app.main import create_app
from app.services import stock
from tests import xl_factory
from tests.conftest import FIXED_NOW, PASSWORDS, login_headers

AF9 = "AF9 Accessories Assembly"
KIT = "Kit Assembly"
RHD = "RHD / RHE Assembly"
PLASTIC = "Plastic Parts"


@pytest.fixture()
def folder(tmp_path):
    return xl_factory.make_folder(tmp_path / "excel")


@pytest.fixture()
def parsed(folder):
    return {p.division: p for p in importer.parse_folder(folder, FIXED_NOW)}


# ---------- reading the layouts ----------


def test_each_sheet_gets_its_division_from_the_file_or_sheet_name(parsed):
    assert set(parsed) == {AF9, KIT, RHD, PLASTIC}


def test_a_folder_without_workbooks_is_an_error(tmp_path):
    with pytest.raises(importer.ImportProblem):
        importer.parse_folder(tmp_path, FIXED_NOW)


def test_a_workbook_with_no_known_layout_is_an_error(tmp_path):
    import openpyxl

    book = openpyxl.Workbook()
    book.active.title = "AF9 notes"
    book.active.append(["just", "text"])
    book.save(tmp_path / "AF9_notes.xlsx")
    with pytest.raises(importer.ImportProblem):
        importer.parse_folder(tmp_path, FIXED_NOW)


def test_matrix_layout_with_a_names_row(parsed):
    af9 = parsed[AF9]
    assert [(p.code, p.name) for p in af9.products] == [
        ("FG-A1", "Alpha 10"), ("FG-A2", "Alpha 20"), ("FG-A3", "Alpha 30")]
    boms = {p.code: p.bom for p in af9.products}
    assert boms["FG-A1"] == {"P-100": 2, "P-101": 1, "P-103": 1}
    assert boms["FG-A3"] == {"P-101": 6, "P-104": 8}
    assert all(p.forecast == {} for p in af9.products)
    assert {c: (p.name, p.vendor) for c, p in af9.parts.items()}["P-102"] == (
        "Cover clip", "In-House")


def test_matrix_layout_reads_the_monthly_forecast_and_uses_the_code_as_the_name(parsed):
    kit = parsed[KIT]
    assert [(p.code, p.name) for p in kit.products] == [
        ("FG-K1", "FG-K1"), ("FG-K2", "FG-K2"), ("FG-K3", "FG-K3")]
    first = kit.products[0]
    assert first.forecast == {date(2026, 9, 1): 1000, date(2026, 10, 1): 1100,
                              date(2026, 11, 1): 1200, date(2026, 12, 1): 1300,
                              date(2027, 1, 1): 1400}
    assert first.bom == {"P-100": 1, "P-200": 1, "P-202": 4}
    assert kit.parts["P-200"].vendor == "Brightline Components"


def test_paired_layout_reads_the_quantities_next_to_each_assembly(parsed):
    rhd = parsed[RHD]
    assert [(p.code, p.name) for p in rhd.products] == [
        ("FG-R1D", "R1 RHD"), ("FG-R1E", "R1 RHE"), ("FG-R2D", "R2 RHD")]
    boms = {p.code: p.bom for p in rhd.products}
    assert boms["FG-R1D"] == {"P-100": 4, "P-301": 1, "P-302": 1}
    assert boms["FG-R1E"]["P-300"] == 2
    assert {p.code: p.forecast for p in rhd.products} == {
        "FG-R1D": {date(2026, 9, 1): 100}, "FG-R1E": {date(2026, 9, 1): 4000},
        "FG-R2D": {date(2026, 9, 1): 1000}}
    assert (rhd.parts["P-100"].origin, rhd.parts["P-300"].origin) == ("local", "import")


def test_plastic_layout_reads_the_moulding_details(parsed):
    plastic = parsed[PLASTIC]
    assert plastic.products == []
    first = plastic.plastics[0]
    assert (first.code, first.name, first.customer, first.raw_material, first.supplier) == (
        "PL-1", "Clear shield", "Northfield Controls", "Clear granules", "Alder Polymers")
    assert (first.cavity, first.cycle_seconds, first.machine_tonnes, first.shot_weight,
            first.runner_weight) == (2, 32.0, 100, 4.4, 2.2)
    assert [p.code for p in plastic.plastics] == ["PL-1", "PL-2", "P-201"]


# ---------- the type rule ----------


@pytest.mark.parametrize(
    ("name", "vendor", "plastic", "expected"),
    [
        ("Contact spring", "Alder Polymers", False, "raw_material"),
        ("Cover clip", "In-House", False, "sub_assembly"),
        ("Cover clip", "in house", False, "sub_assembly"),
        ("Instruction sheet", "Cobalt Precision", False, "consumable"),
        ("Plastic bag", "Brightline Components", False, "consumable"),
        ("Grease tube", "Alder Polymers", False, "consumable"),
        ("Label weight print", "In-House", False, "consumable"),
        ("Master box", "Alder Polymers", False, "consumable"),
        ("Clear shield", "Alder Polymers", True, "finished_good"),
    ],
)
def test_the_type_rule(name, vendor, plastic, expected):
    assert importer.classify(name, vendor, plastic) == expected


@pytest.mark.parametrize(("raw", "expected"), [
    ("Alder Polymers", "Alder Polymers"), ("  Alder   Polymers ", "Alder Polymers"),
    ("0", None), ("-", None), (" na ", None), ("N/A", None), ("", None), (None, None),
])
def test_vendor_names_are_cleaned(raw, expected):
    assert importer.clean_vendor(raw) == expected


@pytest.mark.parametrize(("raw", "expected"), [
    ("ALDER POLYMERS", "Alder Polymers"), ("Alder Polymers", "Alder Polymers"),
    ("XYZ", "XYZ"), ("NORTH PACKAGING INDUSTRIES", "North Packaging Industries"),
    ("In-House", "In-House"), ("BRIGHTON", "Brighton"),
])
def test_all_capitals_are_softened_but_short_acronyms_are_kept(raw, expected):
    assert importer.display_vendor(raw) == expected


# ---------- loading into the database ----------


@pytest.fixture()
def loaded(empty_db, folder):
    with db.new_session() as session:
        seed_module.seed_from_excel(session, folder, now=FIXED_NOW, passwords=PASSWORDS)
    return folder


def rows(model):
    with db.new_session() as session:
        return list(session.scalars(select(model)))


def item(code):
    with db.new_session() as session:
        return session.query(models.Item).filter_by(code=code).one()


def test_items_vendors_and_divisions(loaded):
    items = {i.code: i for i in rows(models.Item)}
    assert set(items) == {"P-100", "P-101", "P-102", "P-103", "P-104", "P-200", "P-201", "P-202",
                          "P-203", "P-300", "P-301", "P-302", "PL-1", "PL-2"}
    assert collections.Counter(i.division for i in items.values()) == {
        AF9: 5, KIT: 3, RHD: 3, PLASTIC: 3}
    assert items["P-100"].division == AF9
    assert items["P-201"].division == PLASTIC
    assert {s.name for s in rows(models.Supplier)} == set(xl_factory.VENDORS)


def test_one_vendor_written_two_ways_becomes_one_supplier(loaded):
    # P-104 says "ALDER POLYMERS" in the file; P-100 says "Alder Polymers"
    with db.new_session() as session:
        names = {i.code: session.get(models.Supplier, i.supplier_id).name
                 for i in session.scalars(select(models.Item))}
    assert names["P-104"] == names["P-100"] == "Alder Polymers"


def test_types_origin_and_plastic_details_are_stored(loaded):
    kinds = {i.code: i.kind for i in rows(models.Item)}
    assert kinds["P-100"] == "raw_material"
    assert kinds["P-102"] == "sub_assembly"
    assert kinds["P-103"] == kinds["P-200"] == kinds["P-203"] == kinds["P-302"] == "consumable"
    assert kinds["PL-1"] == kinds["PL-2"] == kinds["P-201"] == "finished_good"
    assert (item("P-300").origin, item("P-100").origin, item("P-101").origin) == (
        "import", "local", None)
    pl1 = item("PL-1")
    assert (pl1.customer, pl1.raw_material, pl1.cavity, pl1.cycle_seconds, pl1.machine_tonnes,
            pl1.shot_weight, pl1.runner_weight) == (
        "Northfield Controls", "Clear granules", 2, 32.0, 100, 4.4, 2.2)
    assert item("P-201").customer == "Northfield Controls"


def test_assemblies_and_bills_of_materials(loaded):
    products = {p.code: p for p in rows(models.Product)}
    assert set(products) == {"FG-A1", "FG-A2", "FG-A3", "FG-K1", "FG-K2", "FG-K3", "FG-R1D",
                             "FG-R1E", "FG-R2D"}
    assert products["FG-A1"].name == "Alpha 10" and products["FG-A1"].division == AF9
    assert products["FG-K1"].name == "FG-K1" and products["FG-K1"].division == KIT
    assert products["FG-R1D"].division == RHD
    ids = {i.id: i.code for i in rows(models.Item)}
    pids = {p.id: p.code for p in products.values()}
    bom = collections.defaultdict(dict)
    for link in rows(models.ProductItem):
        bom[pids[link.product_id]][ids[link.item_id]] = link.qty_per_unit
    assert bom["FG-A1"] == {"P-100": 2, "P-101": 1, "P-103": 1}
    assert bom["FG-K1"] == {"P-100": 1, "P-200": 1, "P-202": 4}
    p100_products = {code for code, parts in bom.items() if "P-100" in parts}
    assert p100_products == {"FG-A1", "FG-A2", "FG-K1", "FG-R1D", "FG-R1E", "FG-R2D"}


def test_real_forecast_values_are_kept_and_gaps_are_filled_for_six_months(loaded):
    pids = {p.id: p.code for p in rows(models.Product)}
    forecasts = collections.defaultdict(dict)
    for row in rows(models.ProductForecast):
        forecasts[pids[row.product_id]][row.month] = row.qty
    months = [date(2026, 9, 1), date(2026, 10, 1), date(2026, 11, 1), date(2026, 12, 1),
              date(2027, 1, 1), date(2027, 2, 1)]
    assert set(forecasts) == set(pids.values())
    for code, series in forecasts.items():
        assert sorted(series) == months, code
        assert all(q > 0 for q in series.values())
    assert [forecasts["FG-K1"][m] for m in months[:5]] == [1000, 1100, 1200, 1300, 1400]
    assert forecasts["FG-R1D"][months[0]] == 100
    assert forecasts["FG-R1E"][months[0]] == 4000


def test_plastic_parts_without_an_assembly_get_their_own_forecast(loaded):
    codes = {i.id: i.code for i in rows(models.Item)}
    by_item = collections.Counter(codes[r.item_id] for r in rows(models.ItemForecast))
    assert by_item == {"PL-1": 6, "PL-2": 6}


def test_stock_is_invented_consistently(loaded):
    ledger = rows(models.StockLedger)
    items = rows(models.Item)
    assert {r.item_id for r in ledger if r.type == "opening"} == {i.id for i in items}
    balance = collections.defaultdict(int)
    for row in sorted(ledger, key=lambda r: (r.created_at, r.id)):
        balance[row.item_id] += row.qty
        assert balance[row.item_id] >= 0
    with db.new_session() as session:
        held = stock.on_hand_by_item(session)
        statuses = collections.Counter(
            stock.item_status(held.get(i.id, 0), i.min_level) for i in items)
        states = {s.item_id: s.state for s in session.scalars(select(models.ItemAlertState))}
        for i in items:
            assert states[i.id] == stock.item_status(held.get(i.id, 0), i.min_level)
    assert statuses["out"] >= 1 and statuses["low"] >= 1 and statuses["ok"] >= 1


def test_orders_requests_batches_and_users_come_from_the_normal_demo_flow(loaded):
    assert len(rows(models.Order)) == 15
    assert {o.customer for o in rows(models.Order)} <= {"Northfield Controls", "Bluewater Panels"}
    assert {r.status for r in rows(models.Request)} >= {"requested", "ordered", "received"}
    assert {b.status for b in rows(models.Batch)} == {"planned", "in_production", "completed"}
    assert {u.role for u in rows(models.User)} == {"admin", "store_manager", "production",
                                                    "procurement", "viewer"}
    assert len(rows(models.Notification)) >= 4


def test_the_same_files_and_clock_give_the_same_data(empty_db, tmp_path, folder, monkeypatch):
    def snapshot():
        with db.new_session() as session:
            held = stock.on_hand_by_item(session)
            codes = {i.id: i.code for i in session.scalars(select(models.Item))}
            return sorted((codes[i], q) for i, q in held.items())

    with db.new_session() as session:
        seed_module.seed_from_excel(session, folder, now=FIXED_NOW, passwords=PASSWORDS)
    first = snapshot()
    monkeypatch.setenv("STORES_DB_PATH", str(tmp_path / "second.db"))
    db.reset_engines()
    db.init_db()
    with db.new_session() as session:
        seed_module.seed_from_excel(session, folder, now=FIXED_NOW, passwords=PASSWORDS)
    assert snapshot() == first


def test_the_seed_refuses_to_run_twice(loaded, folder):
    with db.new_session() as session, pytest.raises(seed_module.SeedError):
        seed_module.seed_from_excel(session, folder, now=FIXED_NOW, passwords=PASSWORDS)


# ---------- the screens over imported data ----------


@pytest.fixture()
def imported_client(loaded):
    from app import deps

    app = create_app()
    app.dependency_overrides[deps.get_now] = lambda: FIXED_NOW
    with TestClient(app) as client:
        yield client


def test_common_parts_are_found_across_the_imported_divisions(imported_client):
    headers = login_headers(imported_client, "viewer")
    body = imported_client.get("/api/common-parts", headers=headers).json()
    codes = {r["code"]: r for r in body["items"]}
    assert {"P-100", "P-201"} <= set(codes)
    assert {d["division"] for d in codes["P-100"]["divisions"]} == {AF9, KIT, RHD}
    assert {d["division"] for d in codes["P-201"]["divisions"]} == {KIT, PLASTIC}


def test_the_dashboard_forecast_and_stock_master_work_over_imported_data(imported_client):
    headers = login_headers(imported_client, "viewer")
    dash = imported_client.get("/api/dashboard", headers=headers).json()
    assert [d["division"] for d in dash["division_health"]] == [AF9, KIT, RHD, PLASTIC]
    assert sum(d["parts"] for d in dash["division_health"]) == 14
    forecast = imported_client.get("/api/forecast", headers=headers).json()
    assert len(forecast["months"]) == 6 and forecast["total"] == 14
    master = imported_client.get("/api/stock", headers=headers, params={"kind": "consumable"})
    assert {r["code"] for r in master.json()["items"]} == {"P-103", "P-200", "P-203", "P-302"}


# ---------- the command ----------


def test_the_seed_command_reads_a_folder_and_prints_the_credentials(env, folder, capsys):
    assert tasks.seed(["--from-excel", str(folder), "--demo"]) == 0
    printed = capsys.readouterr().out
    assert seed_module.DEMO_PASSWORD in printed
    with db.new_session() as session:
        assert session.query(models.Item).count() == 14


def test_the_seed_command_explains_a_missing_folder(env, tmp_path, capsys):
    assert tasks.seed(["--from-excel", str(tmp_path / "nowhere")]) == 1
    assert "nowhere" in capsys.readouterr().out


def test_the_seed_command_explains_an_empty_folder(env, tmp_path, capsys):
    (tmp_path / "empty").mkdir()
    assert tasks.seed(["--from-excel", str(tmp_path / "empty")]) == 1
    assert "workbook" in capsys.readouterr().out.lower()
