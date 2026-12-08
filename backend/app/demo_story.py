"""The last pass over the demo data, so that every short part has a clear reason.

Most shortages already have a requisition at some step of buying; a few are left for a person
to act on. Every record is made by the same purchasing steps a person uses, dated a few days back.
It also adds invented vendor addresses, agreed prices for repeat parts, and marks the
purchase orders already issued as sent and confirmed. Nothing is emailed.
"""

from __future__ import annotations

import random
from datetime import datetime, timedelta

from sqlalchemy import select
from sqlalchemy.orm import Session

from . import models as m
from .services import planning, po_followup, purchasing, requests, shortfall, stock, substitution
from .timeutil import ist_date

LEFT_TO_ACT_ON = 5  # short parts with nothing raised yet
# the part always left to buy, so the agreed-price route can be tried
ALWAYS_AGREED = {"Nut S40": (2.60, 7)}
NEVER_AGREED = {"Weight label S40"}
TERMS = ("30 days from invoice", "45 days from invoice", "60 days from invoice")
# how far each new requisition has got; most are already with a vendor
STEPS = ("confirmed", "sent", "confirmed", "to_order", "confirmed", "awaiting_approval",
         "confirmed", "quoting", "sent", "need_check")


def tell(session: Session, rng: random.Random, users, now: datetime) -> None:
    _vendors(session, rng, users, now)
    _existing_orders(session, rng, now)
    _cover_short_parts(session, rng, users, now)
    _alternative_parts(session, users, now)


def _vendors(session: Session, rng: random.Random, users, now: datetime) -> None:
    today = ist_date(now)
    names = {}
    for supplier in session.scalars(select(m.Supplier)):
        names[supplier.id] = supplier.name
        if supplier.name != shortfall.IN_HOUSE:
            slug = "".join(c if c.isalnum() else "-" for c in supplier.name.lower())
            supplier.email = f"sales@{slug}.example.test"
    leads = {(r.item_id, r.supplier_id): r for r in session.scalars(select(m.ItemSupplier))}
    paid: dict[int, float] = {}
    for price in session.scalars(select(m.ItemPrice).order_by(m.ItemPrice.effective_date,
                                                              m.ItemPrice.id)):
        paid[price.item_id] = price.unit_price
    made = 0
    for item in session.scalars(select(m.Item).order_by(m.Item.id)):
        if names[item.supplier_id] == shortfall.IN_HOUSE or item.name in NEVER_AGREED:
            continue
        link = leads.get((item.id, item.supplier_id))
        if item.name in ALWAYS_AGREED:
            price, lead = ALWAYS_AGREED[item.name]
            days_left = 150
        elif item.id in paid and rng.random() < 0.45:
            price = paid[item.id]
            lead = (link.lead_time_days if link else None) or 14
            # a few have run out, so the list shows that too
            days_left = -rng.randint(5, 40) if made % 9 == 8 else rng.randint(45, 200)
        else:
            continue
        made += 1
        session.add(m.AgreedPrice(
            item_id=item.id, supplier_id=item.supplier_id, unit_price=round(price, 2),
            lead_time_days=lead, moq=None, payment_terms=rng.choice(TERMS),
            valid_until=today + timedelta(days=days_left), note=None,
            user_id=users["procurement"].id,
            created_at=now - timedelta(days=rng.randint(30, 90))))
    session.flush()


def _existing_orders(session: Session, rng: random.Random, now: datetime) -> None:
    """Issued orders have gone to their vendors; all but the newest two open ones are
    confirmed, so there is something to send and something to confirm."""
    orders = list(session.scalars(select(m.PurchaseOrder).order_by(
        m.PurchaseOrder.issued_at, m.PurchaseOrder.id)))
    still_open = [po for po in orders if not purchasing.po_complete(session, po)]
    unsent = still_open[-1].id if still_open else None
    unconfirmed = still_open[-2].id if len(still_open) > 1 else None
    for po in orders:
        if po.id == unsent:
            continue
        session.add(m.PoSending(po_id=po.id, method="by_hand", sent_to=None,
                                user_id=po.issued_by,
                                created_at=min(po.issued_at + timedelta(hours=2), now)))
        if po.id == unconfirmed:
            continue
        for line in purchasing.po_lines(session, po.id):
            session.add(m.PoConfirmation(
                po_line_id=line.id, qty=line.qty, confirmed_date=po.promised_date,
                reference=f"SO-{rng.randint(1000, 9999)}", note=None, user_id=po.issued_by,
                created_at=min(po.issued_at + timedelta(days=1), now)))
    session.flush()


def _cover_short_parts(session: Session, rng: random.Random, users, now: datetime) -> None:
    status = {s.item.id: s for s in stock.summaries(session, now)}
    rows = [r for r in shortfall.calculate(session, now)
            if not r["make_in_house"]
            and (r["short_for_orders"] > 0 or status[r["item_id"]].status != "ok")]
    open_ = shortfall.open_purchases(session, {r["item_id"] for r in rows})
    # a buyer has already acted on shortages; what is bought is on top of what is coming
    waiting = [r for r in rows if r["short_for_orders"] > 0 or r["item_id"] not in open_]
    # leave a few a person should act on: first the demo part, then those hurting fewest orders
    waiting.sort(key=lambda r: (r["name"] not in ALWAYS_AGREED, r["short_for_orders"] == 0,
                                sum(o["short"] > 0 for o in r["orders"]), r["name"]))
    for number, row in enumerate(waiting[LEFT_TO_ACT_ON:]):
        _requisition(session, rng, users, now, row, STEPS[number % len(STEPS)], number)


def _requisition(session, rng, users, now, row, upto: str, number: int) -> None:
    buyer, boss = users["procurement"], users["purchase_manager"]
    # kept inside this month, so the planning period it was raised against is today's
    month_start = now.replace(day=1, hour=0, minute=0, second=0, microsecond=0)
    started = max(now - timedelta(days=1 + number % 4, hours=rng.randint(1, 6)), month_start)

    def at(hours: int) -> datetime:
        return min(started + timedelta(hours=hours), now - timedelta(minutes=5))

    if upto == "need_check":  # a person's own request is the kind that gets checked
        requests.create_item_request(
            session, item_id=row["item_id"], qty=row["suggested_qty"],
            note="Extra stock asked for by the stores team", user=users["store_manager"],
            now=started)
        return
    request = shortfall.raise_requisition(
        session, quantities={row["item_id"]: row["suggested_qty"]}, months=3, note=None,
        user=users["store_manager"], now=started)
    vendors = purchasing.vendors_for(session, row["item_id"])[:2]
    reply_by = ist_date(now) + timedelta(days=3)
    rfqs = [purchasing.send_rfq(session, request.id, v["supplier_id"], reply_by, buyer, at(3))
            for v in vendors]
    session.flush()
    for rfq in rfqs:
        session.add(m.RfqDispatch(rfq_id=rfq.id, user_id=buyer.id, created_at=at(3)))
    if upto == "quoting":
        return
    line = purchasing._lines(session, request.id)[0]
    paid = purchasing.last_paid(session, row["item_id"])
    base = paid["unit_price"] if paid else round(3 + (row["item_id"] * 37 % 900) / 100, 2)
    for position, (rfq, vendor) in enumerate(zip(rfqs, vendors, strict=True)):
        purchasing.record_quote(
            session, rfq.id, user=buyer, now=at(20 + position),
            lines={line.id: {"unit_price": round(base * (1 + 0.04 * position), 2),
                             "qty_offered": line.qty,
                             "lead_time_days": vendor["lead_time_days"] or 14}},
            payment_terms=rng.choice(TERMS), valid_until=ist_date(now) + timedelta(days=30))
    award = purchasing.submit_award(session, request.id, {line.id: vendors[0]["supplier_id"]},
                                    None, buyer, at(23))
    if upto == "awaiting_approval":
        return
    purchasing.decide_award(session, award.id, "approved", boss, at(25))
    if upto == "to_order":
        return
    for po in purchasing.issue_pos(session, request.id, buyer, at(26)):
        po_followup.mark_sent(session, po.id, user=buyer, now=at(27))
        if upto != "confirmed":
            continue
        day = max(po.promised_date, ist_date(now) + timedelta(days=2))
        for po_line in purchasing.po_lines(session, po.id):
            session.add(m.PoConfirmation(
                po_line_id=po_line.id, qty=po_line.qty, confirmed_date=day,
                reference=f"SO-{rng.randint(1000, 9999)}", note=None, user_id=buyer.id,
                created_at=at(30)))
    session.flush()


# made-up specification values, for the alternative-part examples only
SPECS = (("Material grade", "G2", "", "same", True), ("Key dimension", "6.0", "mm", "same", True),
         ("Minimum strength", "450", "N", "at_least", True),
         ("Surface finish", "Zinc", "", "same", False))


def _describe(session, item, values, user, when) -> None:
    # what the part is: a nut can never stand in for a label
    kind = item.name.rsplit(" ", 1)[0]
    values = (("Part type", kind, "", "same", True), *values)
    for name, value, unit, rule, mandatory in values:
        substitution.save_spec(session, item.id, name=name, value=value, unit=unit,
                               mandatory=mandatory, rule=rule, user=user, now=when)
    listed = "\n".join(f"{name}: {value} {unit}".rstrip() for name, value, unit, _r, _m in values)
    substitution.save_document(
        session, item.id, f"Demo datasheet for {item.name} (made-up values)",
        f"{item.name} ({item.code})\n{listed}", user, when)


def _spare_parts(session, now, row, taken: set[int]) -> list:
    """Bought parts, not used by the products concerned, with enough free to cover the need."""
    positions = planning.positions(session, now)
    products = {t["product_id"] for t in substitution.troubled(session, now)
                if t["item_id"] == row["item_id"]}
    used = set(session.scalars(select(m.ProductItem.item_id).where(
        m.ProductItem.product_id.in_(products))))
    need = sum(o["needed"] for o in row["orders"])
    suppliers = {s.id: s.name for s in session.scalars(select(m.Supplier))}
    original = session.get(m.Item, row["item_id"])
    found = [i for i in session.scalars(select(m.Item).order_by(m.Item.id))
             if i.id not in used and i.id not in taken and i.id != original.id
             and suppliers[i.supplier_id] != shortfall.IN_HOUSE
             and positions[i.id].on_hand - positions[i.id].needed >= need]
    first = original.name.split()[0]
    found.sort(key=lambda i: (i.name.split()[0] != first, i.division != original.division, i.id))
    return found


def _alternative_parts(session: Session, users, now: datetime) -> None:
    """Two short parts to try: one with an alternative already approved for its product, one
    with specifications recorded and nothing approved yet."""
    engineer, quality = users["engineer"], users["quality"]
    then = now - timedelta(days=60)
    trouble = substitution.troubled(session, now)
    rows = [r for r in shortfall.calculate(session, now)
            if r["short_for_orders"] > 0 and not r["make_in_house"]
            and any(t["item_id"] == r["item_id"] for t in trouble)]
    rows.sort(key=lambda r: (r["name"] != "Nut S40", len(r["orders"]), r["name"]))
    taken: set[int] = set()
    done = 0
    for row in rows:
        spare = _spare_parts(session, now, row, taken)
        if len(spare) < 2:
            continue
        original, good, poor = session.get(m.Item, row["item_id"]), spare[0], spare[1]
        taken |= {original.id, good.id, poor.id}
        _describe(session, original, SPECS, engineer, then)
        _describe(session, good, SPECS, engineer, then)
        if done == 0:  # approved some weeks ago, for each product that is waiting
            for product_id in sorted({t["product_id"] for t in trouble
                                      if t["item_id"] == original.id}):
                record = substitution.propose(
                    session, item_id=original.id, alternative_id=good.id,
                    product_id=product_id, conditions="Same assembly steps and torque setting",
                    valid_until=ist_date(now) + timedelta(days=300), user=engineer, now=then)
                for side, who in (("engineering", engineer), ("quality", quality)):
                    substitution.decide(session, record.id, side, "approved", None, who,
                                        then + timedelta(days=3))
        else:  # a second candidate that must be turned down
            thin = tuple((n, "5.0" if n == "Key dimension" else v, u, r, mand)
                         for n, v, u, r, mand in SPECS)
            _describe(session, poor, thin, engineer, then)
        done += 1
        if done == 2:
            break
    session.flush()
