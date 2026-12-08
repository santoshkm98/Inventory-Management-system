"""Bills of materials: what a product is made of, and what a sub-assembly is made of.

A product lists parts (`product_items`). A part that is an in-house sub-assembly can list parts of
its own (`item_components`), to a depth of MAX_DEPTH. Parts are never deleted: removing one switches
it off, and every change is logged with who, when and why.

Building N of a product needs, for each sub-assembly on its list, first what is in stock; only the
rest has to be made, and that rest needs its components. Nothing here is stored except changes.
"""

from __future__ import annotations

from collections import defaultdict
from datetime import datetime

from sqlalchemy import select
from sqlalchemy.orm import Session

from app import models

from . import stock
from .errors import BomError, ItemNotFound, ProductNotFound

MAX_DEPTH = 5
MAX_QTY = 100_000


# ---------- reading ----------


def links(session: Session) -> list[models.ProductItem]:
    """Every part on every product's list that is switched on."""
    return list(session.scalars(
        select(models.ProductItem).where(models.ProductItem.active.is_(True))))


def product_parts(session: Session, product_id: int) -> list[tuple[models.Item, int]]:
    """The parts of one product, with the quantity each unit needs."""
    return [(item, qty) for item, qty in session.execute(
        select(models.Item, models.ProductItem.qty_per_unit)
        .join(models.ProductItem, models.ProductItem.item_id == models.Item.id)
        .where(models.ProductItem.product_id == product_id,
               models.ProductItem.active.is_(True))
        .order_by(models.Item.id)).all()]


def components_of(session: Session, item_id: int) -> list[tuple[models.Item, int]]:
    """The parts a sub-assembly is made from."""
    return [(item, qty) for item, qty in session.execute(
        select(models.Item, models.ItemComponent.qty_per_unit)
        .join(models.ItemComponent, models.ItemComponent.component_item_id == models.Item.id)
        .where(models.ItemComponent.assembly_item_id == item_id,
               models.ItemComponent.active.is_(True))
        .order_by(models.Item.id)).all()]


def _item_ref(item: models.Item) -> dict:
    return {"id": item.id, "code": item.code, "name": item.name, "kind": item.kind,
            "uom": item.uom}


def _node(session: Session, item: models.Item, per_unit: int, held: dict[int, int],
          trail: tuple[int, ...]) -> dict:
    on_hand = held.get(item.id, 0)
    parts = components_of(session, item.id) if len(trail) < MAX_DEPTH else []
    parts = [(c, q) for c, q in parts if c.id not in trail and c.id != item.id]
    return {
        "item": _item_ref(item), "qty_per_unit": per_unit, "on_hand": on_hand,
        "status": stock.item_status(on_hand, item.min_level),
        "children": [_node(session, c, q, held, trail + (item.id,)) for c, q in parts],
    }


def tree(session: Session, product_id: int) -> dict:
    product = session.get(models.Product, product_id)
    if product is None:
        raise ProductNotFound(product_id)
    held = stock.on_hand_by_item(session)
    return {
        "product": {"id": product.id, "code": product.code, "name": product.name,
                    "division": product.division},
        "parts": [_node(session, item, qty, held, ()) for item, qty in
                  product_parts(session, product_id)],
    }


def where_used(session: Session, item_id: int) -> dict:
    """Every product a part goes into, directly or through a sub-assembly."""
    item = session.get(models.Item, item_id)
    if item is None:
        raise ItemNotFound(item_id)
    products = {p.id: p for p in session.scalars(select(models.Product))}
    names = {i.id: i.name for i in session.scalars(select(models.Item))}
    direct: dict[int, list[tuple[int, int]]] = defaultdict(list)
    for link in links(session):
        direct[link.item_id].append((link.product_id, link.qty_per_unit))
    parents: dict[int, list[tuple[int, int]]] = defaultdict(list)
    for part in session.scalars(select(models.ItemComponent).where(
            models.ItemComponent.active.is_(True))):
        parents[part.component_item_id].append((part.assembly_item_id, part.qty_per_unit))

    found: list[dict] = []

    def climb(current: int, via: list[str], seen: tuple[int, ...]) -> None:
        for product_id, qty in direct.get(current, []):
            product = products[product_id]
            found.append({"id": product.id, "code": product.code, "name": product.name,
                          "division": product.division, "qty_per_unit": qty,
                          "via": " › ".join(via) if via else None})
        for assembly_id, _qty in parents.get(current, []):
            if assembly_id not in seen and len(seen) < MAX_DEPTH:
                climb(assembly_id, [names[assembly_id], *via], (*seen, assembly_id))

    climb(item_id, [], (item_id,))
    found.sort(key=lambda row: (row["via"] is not None, row["name"], row["via"] or ""))
    return {"item": _item_ref(item), "products": found,
            "assemblies": [{"id": a, "name": names[a], "qty_per_unit": q}
                           for a, q in parents.get(item_id, [])]}


def explode(session: Session, product_id: int, qty: int) -> dict:
    """What building `qty` units needs.

    `lines` are the product's own parts. For a sub-assembly, `to_make` is what stock does not
    cover. `raw` adds up the parts that have nothing below them, summed over every path."""
    if session.get(models.Product, product_id) is None:
        raise ProductNotFound(product_id)
    if not isinstance(qty, int) or isinstance(qty, bool) or not 0 < qty <= 1_000_000:
        raise BomError("Quantity must be a whole number from 1 to 1,000,000.")
    held = stock.on_hand_by_item(session)
    used_from_stock: dict[int, int] = defaultdict(int)
    raw: dict[int, dict] = {}

    def need(item: models.Item, wanted: int, trail: tuple[int, ...], via: tuple[str, ...]) -> int:
        """Returns how many of the item have to be made (sub-assembly) or bought (anything else)."""
        if wanted <= 0:
            return 0
        parts = components_of(session, item.id) if len(trail) < MAX_DEPTH else []
        parts = [(c, q) for c, q in parts if c.id not in trail and c.id != item.id]
        free = max(0, held.get(item.id, 0) - used_from_stock[item.id])
        covered = min(wanted, free) if parts else 0
        used_from_stock[item.id] += covered
        to_make = wanted - covered
        if not parts:
            row = raw.setdefault(item.id, {"item": _item_ref(item), "needed": 0, "via": []})
            row["needed"] += wanted
            if via and via[-1] not in row["via"]:
                row["via"].append(via[-1])
            return wanted
        for component, per_unit in parts:
            need(component, per_unit * to_make, trail + (item.id,), (*via, item.name))
        return to_make

    lines = []
    for item, per_unit in product_parts(session, product_id):
        wanted = per_unit * qty
        has_parts = bool(components_of(session, item.id))
        to_make = need(item, wanted, (), ())
        lines.append({"item": _item_ref(item), "qty_per_unit": per_unit, "needed": wanted,
                      "on_hand": held.get(item.id, 0), "is_assembly": has_parts,
                      "to_make": to_make if has_parts else 0})
    raw_rows = []
    for row in sorted(raw.values(), key=lambda r: r["item"]["id"]):
        on_hand = held.get(row["item"]["id"], 0)
        raw_rows.append({**row, "on_hand": on_hand, "short_by": max(0, row["needed"] - on_hand)})
    return {"qty": qty, "lines": lines, "raw": raw_rows}


def history(session: Session, *, product_id: int | None = None,
            assembly_item_id: int | None = None, limit: int = 30) -> list[dict]:
    query = select(models.BomChange)
    query = (query.where(models.BomChange.product_id == product_id) if product_id
             else query.where(models.BomChange.assembly_item_id == assembly_item_id))
    rows = session.scalars(query.order_by(models.BomChange.id.desc()).limit(limit)).all()
    items = {i.id: i for i in session.scalars(select(models.Item))}
    users = {u.id: u.name for u in session.scalars(select(models.User))}
    return [{"action": r.action, "item": _item_ref(items[r.item_id]), "old_qty": r.old_qty,
             "new_qty": r.new_qty, "reason": r.reason, "user": users[r.user_id],
             "created_at": r.created_at} for r in rows]


# ---------- changing ----------


def _check_qty(qty) -> None:
    if isinstance(qty, bool) or not isinstance(qty, int) or not 1 <= qty <= MAX_QTY:
        raise BomError(f"Quantity per unit must be a whole number from 1 to {MAX_QTY:,}.")


def _log(session, *, product_id, assembly_item_id, item_id, action, old_qty, new_qty, reason,
         user, now) -> None:
    session.add(models.BomChange(
        product_id=product_id, assembly_item_id=assembly_item_id, item_id=item_id, action=action,
        old_qty=old_qty, new_qty=new_qty, reason=(reason or "").strip()[:300] or None,
        user_id=user.id, created_at=now))
    session.flush()


def _item(session: Session, item_id: int) -> models.Item:
    item = session.get(models.Item, item_id)
    if item is None:
        raise ItemNotFound(item_id)
    return item


def _contains(session: Session, assembly_id: int, target_id: int, depth: int = 0) -> bool:
    """True if `target_id` is the assembly or sits anywhere below it."""
    if assembly_id == target_id:
        return True
    if depth >= MAX_DEPTH:
        return False
    return any(_contains(session, c.id, target_id, depth + 1)
               for c, _q in components_of(session, assembly_id))


def _levels_below(session: Session, item_id: int, depth: int = 0) -> int:
    """How many assembly levels sit below this part (0 when it has no parts of its own)."""
    parts = components_of(session, item_id)
    if not parts or depth >= MAX_DEPTH:
        return 0
    return 1 + max(_levels_below(session, c.id, depth + 1) for c, _q in parts)


def _levels_above(session: Session, item_id: int, depth: int = 0) -> int:
    """How many assemblies this part sits inside, counting the longest chain up."""
    parents = session.scalars(select(models.ItemComponent.assembly_item_id).where(
        models.ItemComponent.component_item_id == item_id,
        models.ItemComponent.active.is_(True))).all()
    if not parents or depth >= MAX_DEPTH:
        return 0
    return 1 + max(_levels_above(session, parent, depth + 1) for parent in parents)


def _product_link(session: Session, product_id: int, item_id: int) -> models.ProductItem | None:
    return session.get(models.ProductItem, (product_id, item_id))


def add_product_part(session: Session, *, product_id: int, item_id: int, qty: int,
                     reason: str | None, user: models.User, now: datetime) -> models.ProductItem:
    if session.get(models.Product, product_id) is None:
        raise ProductNotFound(product_id)
    _item(session, item_id)
    _check_qty(qty)
    link = _product_link(session, product_id, item_id)
    if link is not None and link.active:
        raise BomError("That part is already on this product. Change its quantity instead.")
    old = link.qty_per_unit if link is not None else None
    if link is None:
        link = models.ProductItem(product_id=product_id, item_id=item_id, qty_per_unit=qty,
                                  active=True)
        session.add(link)
    else:
        link.qty_per_unit, link.active = qty, True
    session.flush()
    _log(session, product_id=product_id, assembly_item_id=None, item_id=item_id, action="add",
         old_qty=old, new_qty=qty, reason=reason, user=user, now=now)
    return link


def set_product_part_qty(session: Session, *, product_id: int, item_id: int, qty: int,
                         reason: str | None, user: models.User, now: datetime):
    _check_qty(qty)
    link = _product_link(session, product_id, item_id)
    if link is None or not link.active:
        raise BomError("That part is not on this product.")
    old, link.qty_per_unit = link.qty_per_unit, qty
    session.flush()
    if old != qty:
        _log(session, product_id=product_id, assembly_item_id=None, item_id=item_id,
             action="change", old_qty=old, new_qty=qty, reason=reason, user=user, now=now)
    return link


def remove_product_part(session: Session, *, product_id: int, item_id: int,
                        reason: str | None, user: models.User, now: datetime):
    link = _product_link(session, product_id, item_id)
    if link is None or not link.active:
        raise BomError("That part is not on this product.")
    link.active = False
    session.flush()
    _log(session, product_id=product_id, assembly_item_id=None, item_id=item_id, action="remove",
         old_qty=link.qty_per_unit, new_qty=None, reason=reason, user=user, now=now)
    return link


def _component(session: Session, assembly_id: int, item_id: int) -> models.ItemComponent | None:
    return session.get(models.ItemComponent, (assembly_id, item_id))


def add_component(session: Session, *, assembly_id: int, item_id: int, qty: int,
                  reason: str | None, user: models.User, now: datetime):
    assembly = _item(session, assembly_id)
    _item(session, item_id)
    _check_qty(qty)
    if assembly.kind != "sub_assembly":
        raise BomError("Only a sub-assembly can have parts of its own.")
    if _contains(session, item_id, assembly_id):
        raise BomError("That would make the assembly part of itself.")
    if _levels_above(session, assembly_id) + 2 + _levels_below(session, item_id) > MAX_DEPTH:
        raise BomError(f"Assemblies can be nested at most {MAX_DEPTH} levels deep.")
    row = _component(session, assembly_id, item_id)
    if row is not None and row.active:
        raise BomError("That part is already on this assembly. Change its quantity instead.")
    old = row.qty_per_unit if row is not None else None
    if row is None:
        row = models.ItemComponent(assembly_item_id=assembly_id, component_item_id=item_id,
                                   qty_per_unit=qty, active=True)
        session.add(row)
    else:
        row.qty_per_unit, row.active = qty, True
    session.flush()
    _log(session, product_id=None, assembly_item_id=assembly_id, item_id=item_id, action="add",
         old_qty=old, new_qty=qty, reason=reason, user=user, now=now)
    return row


def set_component_qty(session: Session, *, assembly_id: int, item_id: int, qty: int,
                      reason: str | None, user: models.User, now: datetime):
    _check_qty(qty)
    row = _component(session, assembly_id, item_id)
    if row is None or not row.active:
        raise BomError("That part is not on this assembly.")
    old, row.qty_per_unit = row.qty_per_unit, qty
    session.flush()
    if old != qty:
        _log(session, product_id=None, assembly_item_id=assembly_id, item_id=item_id,
             action="change", old_qty=old, new_qty=qty, reason=reason, user=user, now=now)
    return row


def remove_component(session: Session, *, assembly_id: int, item_id: int,
                     reason: str | None, user: models.User, now: datetime):
    row = _component(session, assembly_id, item_id)
    if row is None or not row.active:
        raise BomError("That part is not on this assembly.")
    row.active = False
    session.flush()
    _log(session, product_id=None, assembly_item_id=assembly_id, item_id=item_id,
         action="remove", old_qty=row.qty_per_unit, new_qty=None, reason=reason, user=user,
         now=now)
    return row
