"""Bills of materials: reading, changing, sub-assemblies and what building N units needs.

Known numbers (see factories.build_catalogue): product "Shield assembly 3P" = 2 x MP-1 + 1 x MP-2.
On hand: MP-1 400 (ok), MP-2 100 (low), MP-3 0 (a sub-assembly), SS-1 500, AO-1 950.
"""

from __future__ import annotations

import pytest
from sqlalchemy import select, text

from app import db, models
from app.services import bom
from app.services.errors import BomError, ItemNotFound, ProductNotFound
from tests import factories
from tests.conftest import FIXED_NOW


@pytest.fixture()
def cat(empty_db):
    with db.new_session() as session:
        catalogue = factories.build_catalogue(session)
        session.commit()
        return {"product": catalogue.product.id, "mp1": catalogue.a.id, "mp2": catalogue.b.id,
                "mp3": catalogue.c.id, "ss1": catalogue.d.id, "ao1": catalogue.e.id,
                "manager": catalogue.users["store_manager"].id}


def change(cat, function, **kwargs):
    with db.new_session() as session:
        user = session.get(models.User, cat["manager"])
        result = function(session, user=user, now=FIXED_NOW, reason=kwargs.pop("reason", None),
                          **kwargs)
        session.commit()
        return result


def add_part(cat, item, qty=1, **kw):
    return change(cat, bom.add_product_part, product_id=cat["product"], item_id=cat[item],
                  qty=qty, **kw)


def add_component(cat, assembly, item, qty=1, **kw):
    return change(cat, bom.add_component, assembly_id=cat[assembly], item_id=cat[item], qty=qty,
                  **kw)


def count(table: str) -> int:
    with db.new_session() as session:
        return session.execute(text(f"select count(*) from {table}")).scalar()


# ---------- reading ----------


def test_a_product_lists_its_parts_with_stock(cat):
    with db.new_session() as session:
        result = bom.tree(session, cat["product"])
    assert result["product"]["name"] == "Shield assembly 3P"
    parts = {p["item"]["code"]: p for p in result["parts"]}
    assert set(parts) == {"MP-1", "MP-2"}
    assert (parts["MP-1"]["qty_per_unit"], parts["MP-1"]["on_hand"], parts["MP-1"]["status"]) \
        == (2, 400, "ok")
    assert (parts["MP-2"]["qty_per_unit"], parts["MP-2"]["on_hand"], parts["MP-2"]["status"]) \
        == (1, 100, "low")
    assert parts["MP-1"]["children"] == []


def test_an_unknown_product_or_item_is_refused(cat):
    with db.new_session() as session:
        with pytest.raises(ProductNotFound):
            bom.tree(session, 999)
        with pytest.raises(ItemNotFound):
            bom.where_used(session, 999)
        with pytest.raises(ProductNotFound):
            bom.explode(session, 999, 10)


# ---------- changing a product's list ----------


def test_a_part_can_be_added_and_the_change_is_logged(cat):
    add_part(cat, "mp3", 3, reason="New lever")
    with db.new_session() as session:
        codes = {i.code: q for i, q in bom.product_parts(session, cat["product"])}
        log = bom.history(session, product_id=cat["product"])
    assert codes == {"MP-1": 2, "MP-2": 1, "MP-3": 3}
    assert [(h["action"], h["item"]["code"], h["old_qty"], h["new_qty"], h["reason"],
             h["user"]) for h in log] == [("add", "MP-3", None, 3, "New lever", "Alex Morgan")]


def test_adding_a_part_twice_is_refused(cat):
    add_part(cat, "mp3")
    with pytest.raises(BomError, match="already"):
        add_part(cat, "mp3")
    with pytest.raises(BomError, match="already"):
        add_part(cat, "mp1")
    assert count("bom_changes") == 1


@pytest.mark.parametrize("qty", [0, -1, 1.5, True, 100_001, "2"])
def test_a_quantity_must_be_a_whole_number_from_1_to_100000(cat, qty):
    with pytest.raises(BomError, match="whole number"):
        add_part(cat, "mp3", qty)
    with pytest.raises(BomError, match="whole number"):
        change(cat, bom.set_product_part_qty, product_id=cat["product"], item_id=cat["mp1"],
               qty=qty)
    assert count("bom_changes") == 0


def test_a_quantity_can_be_changed_and_a_repeat_is_not_logged(cat):
    change(cat, bom.set_product_part_qty, product_id=cat["product"], item_id=cat["mp1"], qty=5,
           reason="Design change")
    change(cat, bom.set_product_part_qty, product_id=cat["product"], item_id=cat["mp1"], qty=5)
    with db.new_session() as session:
        parts = {i.code: q for i, q in bom.product_parts(session, cat["product"])}
        log = bom.history(session, product_id=cat["product"])
    assert parts["MP-1"] == 5
    assert [(h["action"], h["old_qty"], h["new_qty"], h["reason"]) for h in log] == [
        ("change", 2, 5, "Design change")]


def test_a_part_that_is_not_on_the_list_cannot_be_changed_or_removed(cat):
    with pytest.raises(BomError, match="not on this product"):
        change(cat, bom.set_product_part_qty, product_id=cat["product"], item_id=cat["ao1"],
               qty=2)
    with pytest.raises(BomError, match="not on this product"):
        change(cat, bom.remove_product_part, product_id=cat["product"], item_id=cat["ao1"])


def test_removing_a_part_switches_it_off_and_keeps_the_row(cat):
    change(cat, bom.remove_product_part, product_id=cat["product"], item_id=cat["mp2"],
           reason="No longer used")
    with db.new_session() as session:
        assert [i.code for i, _q in bom.product_parts(session, cat["product"])] == ["MP-1"]
        assert [(link.item_id, link.active) for link in session.scalars(
            select(models.ProductItem))] == [(cat["mp1"], True), (cat["mp2"], False)]
        assert [link.item_id for link in bom.links(session)] == [cat["mp1"]]
        log = bom.history(session, product_id=cat["product"])
    assert (log[0]["action"], log[0]["old_qty"], log[0]["new_qty"]) == ("remove", 1, None)
    with pytest.raises(BomError, match="not on this product"):
        change(cat, bom.remove_product_part, product_id=cat["product"], item_id=cat["mp2"])


def test_a_removed_part_can_be_put_back_on_the_same_row(cat):
    change(cat, bom.remove_product_part, product_id=cat["product"], item_id=cat["mp2"])
    add_part(cat, "mp2", 4)
    with db.new_session() as session:
        parts = {i.code: q for i, q in bom.product_parts(session, cat["product"])}
    assert parts == {"MP-1": 2, "MP-2": 4}
    assert count("product_items") == 2


def test_a_part_taken_off_no_longer_counts_anywhere(cat):
    """The shared reading used by the order, batch and forecast calculations."""
    from app.services import batches

    change(cat, bom.remove_product_part, product_id=cat["product"], item_id=cat["mp2"])
    with db.new_session() as session:
        needs = batches.requirements(session, cat["product"], 10)
    assert [(r.code, r.needed) for r in needs] == [("MP-1", 20)]


# ---------- sub-assemblies ----------


def test_only_a_sub_assembly_can_have_parts_of_its_own(cat):
    with pytest.raises(BomError, match="sub-assembly"):
        add_component(cat, "mp1", "ao1")  # MP-1 is a finished good in the catalogue
    with pytest.raises(BomError, match="sub-assembly"):
        add_component(cat, "ss1", "ao1")


def test_a_sub_assembly_shows_its_parts_in_the_tree(cat):
    add_part(cat, "mp3", 1)
    add_component(cat, "mp3", "ao1", 2)
    add_component(cat, "mp3", "ss1", 1)
    with db.new_session() as session:
        result = bom.tree(session, cat["product"])
    lever = next(p for p in result["parts"] if p["item"]["code"] == "MP-3")
    assert [(c["item"]["code"], c["qty_per_unit"], c["on_hand"]) for c in lever["children"]] == [
        ("SS-1", 1, 500), ("AO-1", 2, 950)] or [
        (c["item"]["code"], c["qty_per_unit"], c["on_hand"]) for c in lever["children"]] == [
        ("AO-1", 2, 950), ("SS-1", 1, 500)]


def test_an_assembly_cannot_contain_itself_directly_or_below(cat):
    with pytest.raises(BomError, match="itself"):
        add_component(cat, "mp3", "mp3")
    with db.new_session() as session:
        supplier = session.scalar(select(models.Supplier))
        other = factories.add_item(session, supplier, "SA-9", "Spare assembly",
                                   kind="sub_assembly")
        session.commit()
        cat["other"] = other.id
    add_component(cat, "mp3", "other", 1)
    with pytest.raises(BomError, match="itself"):
        add_component(cat, "other", "mp3", 1)


def test_nesting_is_limited(cat):
    with db.new_session() as session:
        supplier = session.scalar(select(models.Supplier))
        ids = [factories.add_item(session, supplier, f"SA-{n}", f"Level {n}",
                                  kind="sub_assembly").id for n in range(8)]
        session.commit()
    for upper, lower in zip(ids, ids[1:], strict=False):
        try:
            change(cat, bom.add_component, assembly_id=upper, item_id=lower, qty=1)
        except BomError as error:
            assert "levels deep" in str(error)
            return
    raise AssertionError("a chain of eight assemblies was accepted")


def test_removing_a_component_keeps_the_row_and_logs_it(cat):
    add_component(cat, "mp3", "ao1", 2)
    change(cat, bom.remove_component, assembly_id=cat["mp3"], item_id=cat["ao1"], reason="Redesign")
    with db.new_session() as session:
        assert bom.components_of(session, cat["mp3"]) == []
        log = bom.history(session, assembly_item_id=cat["mp3"])
    assert [h["action"] for h in log] == ["remove", "add"]
    assert count("item_components") == 1


def test_a_component_quantity_can_be_changed(cat):
    add_component(cat, "mp3", "ao1", 2)
    change(cat, bom.set_component_qty, assembly_id=cat["mp3"], item_id=cat["ao1"], qty=4)
    with db.new_session() as session:
        assert [(i.code, q) for i, q in bom.components_of(session, cat["mp3"])] == [("AO-1", 4)]
    with pytest.raises(BomError, match="not on this assembly"):
        change(cat, bom.set_component_qty, assembly_id=cat["mp3"], item_id=cat["ss1"], qty=1)


# ---------- building N units ----------


def prepare_lever(cat):
    add_part(cat, "mp3", 1)
    add_component(cat, "mp3", "ao1", 2)
    add_component(cat, "mp3", "ss1", 1)


def test_building_units_needs_each_part_and_the_parts_below_what_must_be_made(cat):
    prepare_lever(cat)
    with db.new_session() as session:
        result = bom.explode(session, cat["product"], 100)
    lines = {ln["item"]["code"]: ln for ln in result["lines"]}
    assert (lines["MP-1"]["needed"], lines["MP-1"]["on_hand"]) == (200, 400)
    assert (lines["MP-2"]["needed"], lines["MP-2"]["on_hand"]) == (100, 100)
    lever = lines["MP-3"]
    assert (lever["needed"], lever["on_hand"], lever["is_assembly"], lever["to_make"]) == (
        100, 0, True, 100)
    assert lines["MP-1"]["is_assembly"] is False and lines["MP-1"]["to_make"] == 0
    raw = {r["item"]["code"]: r for r in result["raw"]}
    assert set(raw) == {"MP-1", "MP-2", "AO-1", "SS-1"}
    assert (raw["AO-1"]["needed"], raw["AO-1"]["via"], raw["AO-1"]["short_by"]) == (
        200, ["Lever arm"], 0)
    assert (raw["SS-1"]["needed"], raw["SS-1"]["short_by"]) == (100, 0)
    assert raw["MP-1"]["via"] == []


def test_stock_of_a_sub_assembly_is_used_before_making_more(cat):
    prepare_lever(cat)
    with db.new_session() as session:
        user = session.get(models.User, cat["manager"])
        factories.add_ledger(session, session.get(models.Item, cat["mp3"]), user, "receipt", 30,
                             FIXED_NOW)
        session.commit()
        result = bom.explode(session, cat["product"], 100)
    lever = next(ln for ln in result["lines"] if ln["item"]["code"] == "MP-3")
    assert (lever["on_hand"], lever["to_make"]) == (30, 70)
    raw = {r["item"]["code"]: r["needed"] for r in result["raw"]}
    assert (raw["AO-1"], raw["SS-1"]) == (140, 70)


def test_nothing_is_made_when_stock_of_the_sub_assembly_is_enough(cat):
    prepare_lever(cat)
    with db.new_session() as session:
        user = session.get(models.User, cat["manager"])
        factories.add_ledger(session, session.get(models.Item, cat["mp3"]), user, "receipt", 500,
                             FIXED_NOW)
        session.commit()
        result = bom.explode(session, cat["product"], 100)
    assert {r["item"]["code"] for r in result["raw"]} == {"MP-1", "MP-2"}


def test_a_short_raw_part_is_reported(cat):
    prepare_lever(cat)
    with db.new_session() as session:
        result = bom.explode(session, cat["product"], 600)
    raw = {r["item"]["code"]: r for r in result["raw"]}
    assert (raw["AO-1"]["needed"], raw["AO-1"]["on_hand"], raw["AO-1"]["short_by"]) == (
        1200, 950, 250)
    assert raw["MP-1"]["short_by"] == 800  # 1,200 needed, 400 on hand
    assert raw["SS-1"]["short_by"] == 100  # 600 needed, 500 on hand


@pytest.mark.parametrize("qty", [0, -5, 1.5, True, 1_000_001])
def test_the_quantity_to_build_is_checked(cat, qty):
    with db.new_session() as session, pytest.raises(BomError):
        bom.explode(session, cat["product"], qty)


def test_exploding_changes_nothing(cat):
    prepare_lever(cat)
    before = (count("bom_changes"), count("stock_ledger"), count("product_items"))
    with db.new_session() as session:
        bom.explode(session, cat["product"], 50)
    assert (count("bom_changes"), count("stock_ledger"), count("product_items")) == before


# ---------- where used ----------


def test_where_a_part_is_used_directly(cat):
    with db.new_session() as session:
        result = bom.where_used(session, cat["mp1"])
    assert result["products"] == [{
        "id": cat["product"], "code": result["products"][0]["code"], "name": "Shield assembly 3P",
        "division": "Plastic Parts", "qty_per_unit": 2, "via": None}]
    assert result["assemblies"] == []


def test_where_a_part_is_used_through_an_assembly(cat):
    prepare_lever(cat)
    with db.new_session() as session:
        result = bom.where_used(session, cat["ao1"])
    assert [(p["name"], p["via"]) for p in result["products"]] == [
        ("Shield assembly 3P", "Lever arm")]
    assert result["assemblies"] == [{"id": cat["mp3"], "name": "Lever arm", "qty_per_unit": 2}]


def test_a_part_that_is_nowhere_is_used_nowhere(cat):
    with db.new_session() as session:
        assert bom.where_used(session, cat["ss1"]) == {
            "item": {"id": cat["ss1"], "code": "SS-1", "name": "Wiring set 3P",
                     "kind": "consumable", "uom": "pcs"},
            "products": [], "assemblies": []}


def test_a_removed_part_is_not_where_used(cat):
    change(cat, bom.remove_product_part, product_id=cat["product"], item_id=cat["mp1"])
    with db.new_session() as session:
        assert bom.where_used(session, cat["mp1"])["products"] == []


def test_bom_changes_are_history_rows_that_are_never_edited_or_deleted(cat):
    add_part(cat, "mp3")
    with db.new_session() as session, pytest.raises(Exception, match="never edited"):
        session.execute(text("update bom_changes set reason = 'x'"))
    with db.new_session() as session, pytest.raises(Exception, match="never deleted"):
        session.execute(text("delete from bom_changes"))


def test_an_older_database_gets_the_new_column(tmp_path, monkeypatch):
    """A product_items table made before `active` existed is upgraded, keeping its rows on."""
    import sqlite3

    path = tmp_path / "old.db"
    connection = sqlite3.connect(path)
    connection.executescript(
        "create table product_items (product_id integer, item_id integer, qty_per_unit integer,"
        " primary key (product_id, item_id)); insert into product_items values (1, 2, 3);")
    connection.commit()
    connection.close()
    monkeypatch.setenv("STORES_DB_PATH", str(path))
    db.reset_engines()
    engine = db.get_engine()
    db._add_missing_columns(engine)
    with engine.connect() as conn:
        assert conn.execute(text("select active from product_items")).fetchall() == [(1,)]
    db._add_missing_columns(engine)  # running it again changes nothing
    db.reset_engines()
