"""Target prices and negotiation rounds with a vendor (SPEC 7.4). The figures and the next move
are plain code; a language model only words the counter-offer, and a person sends it.

The target for a part is the lowest of the last price paid and what other vendors quote. A quote
is above, below or in line (within 2%) with it. There is no financial budget.
"""

from __future__ import annotations

import json
from datetime import datetime

from sqlalchemy import select
from sqlalchemy.orm import Session

from app import models

from . import purchasing
from .errors import InvalidTransition

IN_LINE = 0.02
LOWEST_ASK = 0.85  # never suggest asking below 85% of what is quoted now
SMALL_MOVE = 0.01  # a vendor who moved less than this has probably finished
MAX_ROUNDS = 3


def target_for(last_paid: dict | None, others: list[tuple[str, float]]) -> tuple:
    """(target price or None, the figures it rests on)."""
    marks = []
    if last_paid:
        marks.append((last_paid["unit_price"],
                      f"Last paid {last_paid['unit_price']} on {last_paid['effective_date']}"))
    marks += [(price, f"{vendor} quoted {price}") for vendor, price in others]
    if not marks:
        return None, []
    best = min(price for price, _text in marks)
    return best, [text for price, text in sorted(marks)]


def position_of(quoted: float, target: float | None) -> str:
    if target is None:
        return "no_reference"
    gap = (quoted - target) / target
    if gap > IN_LINE:
        return "above"
    return "below" if gap < -IN_LINE else "in_line"


def suggested_ask(quoted: float, target: float | None, rounds_sent: int) -> float | None:
    """First ask for the target; later, meet half way. Never below 85% of the quote."""
    if position_of(quoted, target) != "above":
        return None
    wanted = target if rounds_sent == 0 else (quoted + target) / 2
    return round(max(wanted, quoted * LOWEST_ASK), 2)


def _rounds(session: Session, rfq_id: int) -> list[models.NegotiationRound]:
    return list(session.scalars(select(models.NegotiationRound).where(
        models.NegotiationRound.rfq_id == rfq_id).order_by(models.NegotiationRound.id)))


def sent_at(session: Session, round_id: int) -> datetime | None:
    return session.scalar(select(models.NegotiationSent.created_at).where(
        models.NegotiationSent.round_id == round_id))


def _prices(session: Session, quote_id: int) -> dict[int, float]:
    return {line.request_line_id: line.unit_price for line in session.scalars(
        select(models.QuoteLine).where(models.QuoteLine.quote_id == quote_id))}


def _reply_to(session: Session, row: models.NegotiationRound) -> models.Quote | None:
    """The vendor's first quote recorded after the counter-offer's quote."""
    return session.scalars(select(models.Quote).where(
        models.Quote.rfq_id == row.rfq_id, models.Quote.id > row.quote_id)
        .order_by(models.Quote.id).limit(1)).first()


def history(session: Session, rfq_id: int) -> list[dict]:
    """Every counter-offer that was sent, plus a draft still waiting to be sent."""
    rows = _rounds(session, rfq_id)
    names = {u.id: u.name for u in session.scalars(select(models.User))}
    out, number = [], 0
    for index, row in enumerate(rows):
        sent = sent_at(session, row.id)
        if sent is None and index != len(rows) - 1:
            continue  # a draft that was replaced before it was sent
        if sent is not None:
            number += 1
        reply = _reply_to(session, row) if sent is not None else None
        replied = _prices(session, reply.id) if reply and not reply.declined else {}
        asks = json.loads(row.asks)
        for ask in asks:
            now_price = replied.get(ask["request_line_id"])
            ask["replied_price"] = now_price
            ask["moved_pct"] = None if now_price is None else round(
                (ask["quoted_price"] - now_price) / ask["quoted_price"] * 100, 1)
        status = ("draft" if sent is None else "sent" if reply is None
                  else "declined" if reply.declined else "answered")
        out.append({
            "id": row.id, "number": number if sent is not None else number + 1,
            "status": status, "subject": row.subject, "body": row.body,
            "written_by": row.written_by, "drafted_by": names[row.user_id],
            "drafted_at": row.created_at, "sent_at": sent, "asks": asks})
    return out


def next_move(lines: list[dict], rounds: list[dict]) -> tuple[str, str]:
    """What to do with one vendor now, and a sentence saying why."""
    sent = [r for r in rounds if r["status"] != "draft"]
    if rounds and rounds[-1]["status"] == "draft":
        return "send", "Send the drafted counter-offer, then mark it sent."
    if sent and sent[-1]["status"] == "sent":
        return "waiting", "Waiting for the vendor to answer. Record the reply when it comes."
    if sent and sent[-1]["status"] == "declined":
        return "stop", "The vendor declined. Choose from the other quotes."
    if all(line["position"] == "no_reference" for line in lines):
        return "no_reference", ("There is no past price or other quote to compare with. Ask "
                                "another vendor, or decide on this quote.")
    if not any(line["position"] == "above" for line in lines):
        return "accept", "The prices are in line with or below the target. No counter is needed."
    if len(sent) >= MAX_ROUNDS:
        return "stop", f"{MAX_ROUNDS} rounds are done. Compare the quotes and decide."
    if sent:
        moves = [a["moved_pct"] for a in sent[-1]["asks"] if a["moved_pct"] is not None]
        if not moves or max(moves) < SMALL_MOVE * 100:
            return "stop", "The vendor hardly moved last time. Compare the quotes and decide."
    return "counter", "The price is above the target. A counter-offer is worth sending."


def overview(session: Session, request_id: int, now: datetime) -> dict:
    """Each vendor with a live quote: quoted against target, the rounds so far, the next move."""
    compare = purchasing.comparison(session, request_id, now)
    asked = {row["supplier_id"]: row for row in compare["asked"]}
    vendors: dict[int, dict] = {}
    for part in compare["lines"]:
        for offer in part["offers"]:
            supplier_id = offer["supplier_id"]
            entry = vendors.setdefault(supplier_id, {
                "supplier_id": supplier_id, "supplier": offer["supplier"],
                "rfq_id": asked[supplier_id]["rfq_id"], "lines": []})
            others = [(o["supplier"], o["unit_price"]) for o in part["offers"]
                      if o["supplier_id"] != supplier_id and o["covers_qty"]]
            target, evidence = target_for(part["last_paid"], others)
            entry["lines"].append({
                "request_line_id": part["request_line_id"], "name": part["name"],
                "qty": part["qty"], "quoted": offer["unit_price"], "target": target,
                "evidence": evidence, "position": position_of(offer["unit_price"], target),
                "gap_pct": None if target is None else round(
                    (offer["unit_price"] - target) / target * 100, 1),
                "lead_time_days": offer["lead_time_days"], "in_time": offer["in_time"]})
    out = []
    for entry in vendors.values():
        rounds = history(session, entry["rfq_id"])
        done = sum(r["status"] != "draft" for r in rounds)
        for line in entry["lines"]:
            line["suggested_ask"] = suggested_ask(line["quoted"], line["target"], done)
        move, advice = next_move(entry["lines"], rounds)
        out.append({**entry, "rounds": rounds, "next_move": move, "advice": advice})
    out.sort(key=lambda v: v["supplier"])
    return {"request_id": request_id, "need_by": compare["need_by"], "vendors": out}


def _open_rfq(session: Session, rfq_id: int) -> models.Rfq:
    rfq = session.get(models.Rfq, rfq_id)
    if rfq is None:
        raise purchasing.PurchasingError("That RFQ does not exist.")
    request = session.get(models.Request, rfq.request_id)
    if request.status != "requested":
        raise InvalidTransition("This requisition is no longer open for quotes.")
    award = purchasing._latest_award(session, request.id)
    if award is not None and purchasing.award_state(session, award) != "rejected":
        raise InvalidTransition("This requisition already has an award.")
    return rfq


def counter_facts(session: Session, rfq_id: int, asks: dict[int, float],
                  now: datetime) -> dict:
    """Checks what the person wants to ask for and gathers the facts the wording may use."""
    rfq = _open_rfq(session, rfq_id)
    vendor = next((v for v in overview(session, rfq.request_id, now)["vendors"]
                   if v["rfq_id"] == rfq.id), None)
    if vendor is None:
        raise InvalidTransition("There is no live quote from this vendor to answer.")
    if vendor["next_move"] == "waiting":
        raise InvalidTransition("A counter-offer is already out. Record the reply first.")
    if not asks:
        raise purchasing.PurchasingError("Enter a price to ask for.")
    lines = {line["request_line_id"]: line for line in vendor["lines"]}
    chosen = []
    for line_id, price in asks.items():
        line = lines.get(line_id)
        if line is None:
            raise purchasing.PurchasingError("That part is not in this vendor's quote.")
        if isinstance(price, bool) or not isinstance(price, (int, float)) or price <= 0:
            raise purchasing.PurchasingError("A price must be more than zero.")
        if price >= line["quoted"]:
            raise purchasing.PurchasingError(
                f"Ask for less than the {line['quoted']} quoted for {line['name']}.")
        chosen.append({"request_line_id": line_id, "part": line["name"],
                       "quantity": line["qty"], "quoted_price": line["quoted"],
                       "asking_price": round(float(price), 2),
                       # other vendors' prices are confidential: only our own past price
                       # may be given as a reason in a letter
                       "reasons": [r for r in line["evidence"] if r.startswith("Last paid")]})
    request = session.get(models.Request, rfq.request_id)
    number = sum(r["status"] != "draft" for r in vendor["rounds"]) + 1
    return {"vendor": vendor["supplier"], "our_reference": request.number,
            "round": number, "asks": chosen}


def template(facts: dict) -> dict:
    """The counter-offer as a fixed letter, used when no model is there to word it."""
    lines = [f"- {a['part']}, {a['quantity']} units: you quoted Rs {a['quoted_price']} each; "
             f"could you offer Rs {a['asking_price']}?" for a in facts["asks"]]
    body = "\n".join([f"Dear {facts['vendor']} team,", "",
                      f"Thank you for your quotation for our reference "
                      f"{facts['our_reference']}. We would like to ask for a better price:",
                      "", *lines, "",
                      "Please let us know whether you can meet this, with your delivery time.",
                      "", "Thank you."])
    return {"subject": f"Price discussion - {facts['our_reference']}", "body": body}


def save_round(session: Session, rfq_id: int, facts: dict, wording: dict, written_by: str,
               user: models.User, now: datetime) -> models.NegotiationRound:
    quote = purchasing._latest_quote(session, rfq_id)
    row = models.NegotiationRound(
        rfq_id=rfq_id, quote_id=quote.id, asks=json.dumps(facts["asks"]),
        subject=wording["subject"][:200], body=wording["body"][:4000],
        written_by=written_by, user_id=user.id, created_at=now)
    session.add(row)
    session.flush()
    return row


def mark_sent(session: Session, round_id: int, user: models.User,
              now: datetime) -> models.NegotiationSent:
    """A person says they sent the counter-offer from their own mail."""
    row = session.get(models.NegotiationRound, round_id)
    if row is None:
        raise purchasing.PurchasingError("That counter-offer does not exist.")
    _open_rfq(session, row.rfq_id)
    if _rounds(session, row.rfq_id)[-1].id != row.id:
        raise InvalidTransition("A newer draft replaced this one.")
    if sent_at(session, row.id) is not None:
        raise InvalidTransition("This counter-offer is already marked as sent.")
    done = models.NegotiationSent(round_id=row.id, user_id=user.id, created_at=now)
    session.add(done)
    session.flush()
    return done


def rfq_sent_at(session: Session, rfq_id: int) -> datetime | None:
    return session.scalar(select(models.RfqDispatch.created_at).where(
        models.RfqDispatch.rfq_id == rfq_id))


def mark_rfq_sent(session: Session, rfq_id: int, user: models.User,
                  now: datetime) -> models.RfqDispatch:
    _open_rfq(session, rfq_id)
    if rfq_sent_at(session, rfq_id) is not None:
        raise InvalidTransition("This request for quotation is already marked as sent.")
    row = models.RfqDispatch(rfq_id=rfq_id, user_id=user.id, created_at=now)
    session.add(row)
    session.flush()
    return row
