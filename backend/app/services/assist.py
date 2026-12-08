"""Prepares buying work and stops where a person must decide.

It picks approved vendors and writes the enquiry drafts, and once the replies are in it says
which offer it suggests. It sends nothing: there is no send step in this module. A person
confirms the exact text, sends it from their own mail and marks it sent. Only then is the
vendor recorded as asked, through the same step a person has always used.

Drafts and decisions are never edited. A change is a new draft, so an earlier confirmation
does not carry over to it. Where a request stands is worked out from the records.
"""

from __future__ import annotations

import hashlib
import json
import logging
from datetime import date, datetime, timedelta

from sqlalchemy import select
from sqlalchemy.orm import Session

from app import models
from app.ai import purchasing_agents as writer
from app.ai.provider import ProviderError
from app.timeutil import ist_date

from . import agent_facts, negotiation, po_followup, purchasing, quotation, read_cache
from .errors import InvalidTransition

logger = logging.getLogger("stores.assist")

MAX_VENDORS = 3
ENQUIRY_SYSTEM = (
    "You write short, polite requests for quotation for the purchasing team of a manufacturer. "
    "Use only the facts given. Do not invent figures or dates. Say nothing about why the parts "
    "are needed, stock levels, urgency or other vendors. All amounts are in Indian rupees, "
    "written as Rs. Write dates like 7 Dec 2026. Write "
    "ordinary sentences and a list: no headings or labels such as 'Situation'. Keep it under "
    "150 words. End with 'Thank you.' and no name. Answer with one JSON object and nothing "
    "else."
)
NOT_IN_AN_ENQUIRY = ("situation:", "in stock", "stock level", "shortage", "customer order",
                     "$", "usd", "dollar", "euro", "\u20ac", "\u00a3")
MODES = ("trial", "on", "off")
DEFAULTS = {"mode": "trial", "paused": False, "reply_days": 2}


class AssistError(ValueError):
    """A step that is not allowed. The message says why."""


def _day(value: date) -> str:
    return f"{value.day} {value:%b %Y}"


# ---------- settings ----------


def settings(session: Session) -> dict:
    row = session.scalars(select(models.AutomationSetting)
                          .order_by(models.AutomationSetting.id.desc()).limit(1)).first()
    if row is None:
        return {**DEFAULTS, "changed_by": None, "changed_at": None}
    who = session.get(models.User, row.user_id)
    return {"mode": row.mode, "paused": row.paused, "reply_days": row.reply_days,
            "changed_by": who.name, "changed_at": row.created_at}


def save_settings(session: Session, *, mode: str, paused: bool, reply_days: int,
                  user: models.User, now: datetime) -> dict:
    if mode not in MODES:
        raise AssistError("Choose Trial, On or Off.")
    if not 1 <= reply_days <= 30:
        raise AssistError("Days to wait for a reply must be between 1 and 30.")
    session.add(models.AutomationSetting(mode=mode, paused=paused, reply_days=reply_days,
                                         user_id=user.id, created_at=now))
    session.flush()
    return settings(session)


def preparing(setting: dict) -> bool:
    return setting["mode"] != "off" and not setting["paused"]


def acting(setting: dict) -> bool:
    """Whether drafts can be confirmed and sent."""
    return setting["mode"] == "on" and not setting["paused"]


# ---------- drafts ----------


def _key(draft: models.SupplierDraft) -> tuple:
    return (draft.supplier_id, draft.kind, draft.ref_id, draft.tag)


def latest_drafts(session: Session, request_id: int) -> dict[tuple, models.SupplierDraft]:
    """The newest version of each message on this requisition."""
    rows = read_cache.grouped(session, models.SupplierDraft, "request_id").get(request_id, [])
    return {_key(row): row for row in rows}


def _decision(session: Session, draft_id: int) -> models.DraftDecision | None:
    rows = read_cache.grouped(session, models.DraftDecision, "draft_id").get(draft_id)
    return rows[-1] if rows else None


def _rfq(session: Session, request_id: int, supplier_id: int) -> models.Rfq | None:
    for rfq in read_cache.grouped(session, models.Rfq, "request_id").get(request_id, []):
        if rfq.supplier_id == supplier_id:
            return rfq
    return None


def draft_state(session: Session, draft: models.SupplierDraft) -> str:
    """"to_confirm", "ready" (confirmed, not yet sent), "sent" or "skipped"."""
    if draft.kind == "enquiry" and _rfq(session, draft.request_id, draft.supplier_id):
        return "sent"
    if draft.kind == "po" and purchasing.sending_of(session, draft.ref_id):
        return "sent"
    decision = _decision(session, draft.id)
    if decision is None:
        return "to_confirm"
    return {"confirmed": "ready", "sent": "sent"}.get(decision.decision, "skipped")


def still_wanted(session: Session, draft: models.SupplierDraft) -> bool:
    """Whether events have not overtaken a message that was never sent."""
    request = session.get(models.Request, draft.request_id)
    if draft.kind == "pochange":  # still to be told, even when the change closed the order
        return True
    if request.status not in ("requested", "ordered"):
        return False
    if draft.kind in ("enquiry", "counter"):
        award = purchasing._latest_award(session, request.id)
        if award is not None and purchasing.award_state(session, award) != "rejected":
            return False
    if draft.kind == "reminder":
        return purchasing._latest_quote(session, draft.ref_id) is None
    if draft.kind == "counter":
        quote = purchasing._latest_quote(session, draft.ref_id)
        return quote is not None and draft.tag == f"q{quote.id}"
    if draft.kind in ("followup", "po"):
        po = session.get(models.PurchaseOrder, draft.ref_id)
        if purchasing.po_complete(session, po):
            return False
        if draft.kind == "followup" and draft.tag == "date":
            return purchasing.send_state(session, po) != "confirmed"
        if draft.kind == "followup":
            return draft.tag == f"late{purchasing.expected_date(session, po)}"
    return True


def open_drafts(session: Session, request_id: int) -> list[tuple]:
    """(draft, state) for messages still to be dealt with, oldest first."""
    out = []
    for draft in sorted(latest_drafts(session, request_id).values(), key=lambda d: d.id):
        state = draft_state(session, draft)
        if state != "sent" and still_wanted(session, draft):
            out.append((draft, state))
    return out


def need_date(session: Session, request: models.Request) -> date | None:
    """The date the parts are wanted: the earliest order, else the first short date."""
    found = purchasing.need_by(session, request.id)
    if found is not None:
        return found
    ids = [line.id for line in purchasing._lines(session, request.id)]
    dates = [s.short_date for s in session.scalars(select(models.RequestSnapshot).where(
        models.RequestSnapshot.request_line_id.in_(ids))) if s.short_date]
    return min(dates, default=None)


def candidates(session: Session, request: models.Request, now: datetime) -> list[dict]:
    """Approved vendors for the parts, the usual one first, each with the reasons."""
    today, wanted = ist_date(now), need_date(session, request)
    found: dict[int, dict] = {}
    for line in purchasing._lines(session, request.id):
        for vendor in purchasing.vendors_for(session, line.item_id):
            entry = found.setdefault(vendor["supplier_id"], {
                "supplier_id": vendor["supplier_id"], "name": vendor["name"],
                "preferred": False, "lead": vendor["lead_time_days"], "lines": []})
            entry["preferred"] = entry["preferred"] or vendor["preferred"]
            entry["lines"].append(line)
    out = []
    for entry in found.values():
        reasons = ["Usual vendor" if entry["preferred"] else "Approved vendor"]
        if entry["lead"] is not None:
            text = f"delivers in {entry['lead']} days"
            if wanted is not None and today + timedelta(days=entry["lead"]) > wanted:
                text += ", after the date needed"
            reasons.append(text)
        out.append({**entry, "why": ", ".join(reasons)})
    out.sort(key=lambda e: (not e["preferred"], e["lead"] if e["lead"] is not None else 999,
                            e["name"]))
    return out[:MAX_VENDORS]


def _template(request, vendor: str, parts: list[dict], wanted: date | None,
              reply_by: date) -> tuple[str, str]:
    more = f" and {len(parts) - 1} more" if len(parts) > 1 else ""
    subject = f"Quotation request {request.number}: {parts[0]['name']}{more}"
    listed = "\n".join(f"- {p['name']} ({p['code']}): {p['quantity']:,} {p['unit']}"
                       for p in parts)
    need = f"Needed by: {_day(wanted)}" if wanted else "Needed as soon as possible."
    body = (f"Dear {vendor} team,\n\nPlease send us your quotation for:\n\n{listed}\n\n{need}\n"
            f"Please reply by: {_day(reply_by)}\n\nIn your quotation please give:\n"
            "- unit price\n- minimum order quantity\n- delivery time in days\n"
            "- payment terms\n- freight and taxes\n- how long the price is valid\n\n"
            f"Please quote our reference {request.number}.\n\nThank you.")
    return subject, body


def _compose(provider, request, vendor: str, parts: list[dict], wanted: date | None,
             reply_by: date) -> tuple[str, str, str]:
    """(subject, body, origin). The AI's wording is used only when every figure in it comes from
    the facts and every quantity is there; otherwise the standard wording is."""
    subject, body = _template(request, vendor, parts, wanted, reply_by)
    if provider is None:
        return subject, body, "standard"
    facts = {"vendor": vendor, "reference": request.number, "parts": parts,
             "needed_by": _day(wanted) if wanted else "as soon as possible",
             "reply_by": _day(reply_by),
             "ask_for": ["unit price", "minimum order quantity", "delivery time in days",
                         "payment terms", "freight and taxes", "price validity"]}
    prompt = ("Facts (JSON):\n" + json.dumps(facts) + "\n\nWrite a request for quotation to "
              "this vendor. List each part on its own line with its code and quantity, and "
              'ask for each item in ask_for. JSON: {"subject": string, "body": string}')
    try:
        raw = writer._checked(provider, ENQUIRY_SYSTEM, prompt, facts, ["subject", "body"])
    except (ProviderError, ValueError):
        return subject, body, "standard"
    text, title = str(raw.get("body") or "")[:3000], str(raw.get("subject") or "")[:200]
    complete = all(f"{p['quantity']:,}" in text or str(p["quantity"]) in text for p in parts)
    if raw.get("unverified") or not complete or not title \
            or any(words in text.lower() for words in NOT_IN_AN_ENQUIRY):
        return subject, body, "standard"
    text = text.strip()
    if not text.lower().startswith("dear"):
        text = f"Dear {vendor} team," + chr(10) * 2 + text
    return title, text, "ai"


def _new(session, request_id, supplier_id, kind, ref_id, tag, subject, body, reply_by, why,
         now, origin="standard", asks=None) -> int:
    """Adds a message unless one for the same purpose exists already."""
    if (supplier_id, kind, ref_id, tag) in latest_drafts(session, request_id):
        return 0
    session.add(models.SupplierDraft(
        request_id=request_id, supplier_id=supplier_id, kind=kind, ref_id=ref_id, tag=tag,
        subject=subject[:200], body=body[:6000], reply_by=reply_by, why=why[:300],
        origin=origin, asks=None if asks is None else json.dumps(asks), user_id=None,
        created_at=now))
    session.flush()
    return 1


def _enquiries(session, request, now, provider) -> int:
    if latest_drafts(session, request.id):
        return 0
    reply_by = ist_date(now) + timedelta(days=settings(session)["reply_days"])
    items = {i.id: i for i in session.scalars(select(models.Item))}
    wanted = need_date(session, request)
    written = []
    for vendor in candidates(session, request, now):  # words first: this part can be slow
        parts = [{"name": items[ln.item_id].name, "code": items[ln.item_id].code,
                  "quantity": ln.qty, "unit": items[ln.item_id].uom} for ln in vendor["lines"]]
        written.append((vendor, _compose(provider, request, vendor["name"], parts, wanted,
                                         reply_by)))
    return sum(_new(session, request.id, vendor["supplier_id"], "enquiry", None, "", subject,
                    body, reply_by, vendor["why"], now, origin)
               for vendor, (subject, body, origin) in written)


def _reminders(session, request, now) -> int:
    today, made = ist_date(now), 0
    names = {s.id: s.name for s in session.scalars(select(models.Supplier))}
    for rfq in read_cache.grouped(session, models.Rfq, "request_id").get(request.id, []):
        if rfq.reply_by >= today or purchasing._latest_quote(session, rfq.id) is not None:
            continue
        until = today + timedelta(days=settings(session)["reply_days"])
        body = (f"Dear {names[rfq.supplier_id]} team,\n\nWe have not yet received your "
                f"quotation for our reference {request.number}, which was due on "
                f"{_day(rfq.reply_by)}.\n\nPlease send it by {_day(until)}, or tell us if you "
                "will not quote.\n\nThank you.")
        late = (today - rfq.reply_by).days
        made += _new(session, request.id, rfq.supplier_id, "reminder", rfq.id,
                     f"by{rfq.reply_by}", f"Reminder: quotation for {request.number}", body,
                     until, f"Quotation is {_n(late, 'day')} late", now)
    return made


def _counter_wording(provider, facts: dict) -> tuple[str, str, str]:
    plain = negotiation.template(facts)
    if provider is None:
        return plain["subject"], plain["body"], "standard"
    prompt = ("Facts (JSON):\n" + json.dumps(facts, default=str) + "\n\nWrite a polite "
              "counter-offer asking for each asking_price. You may give a reason only if it is "
              'in that part\'s reasons. JSON: {"subject": string, "body": string}')
    try:
        raw = writer._checked(provider, ENQUIRY_SYSTEM, prompt, facts, ["subject", "body"])
    except (ProviderError, ValueError):
        return plain["subject"], plain["body"], "standard"
    text, title = str(raw.get("body") or "").strip()[:3000], str(raw.get("subject") or "")[:200]
    asked = all(f"{a['asking_price']:g}" in text or f"{a['asking_price']:.2f}" in text
                for a in facts["asks"])
    if raw.get("unverified") or not asked or not title \
            or any(words in text.lower() for words in NOT_IN_AN_ENQUIRY):
        return plain["subject"], plain["body"], "standard"
    return title, text, "ai"


def _counters(session, request, now, provider) -> int:
    """A counter-offer where a vendor's price is above a target there is evidence for."""
    if suggestion(session, request.id) is None:
        return 0
    made = 0
    for vendor in negotiation.overview(session, request.id, now)["vendors"]:
        if vendor["next_move"] != "counter":
            continue
        quote = purchasing._latest_quote(session, vendor["rfq_id"])
        key = (vendor["supplier_id"], "counter", vendor["rfq_id"], f"q{quote.id}")
        if key in latest_drafts(session, request.id):
            continue
        asks = {ln["request_line_id"]: ln["suggested_ask"] for ln in vendor["lines"]
                if ln["position"] == "above" and ln["suggested_ask"]
                and ln["suggested_ask"] < ln["quoted"]}
        if not asks:
            continue
        facts = negotiation.counter_facts(session, vendor["rfq_id"], asks, now)
        subject, body, origin = _counter_wording(provider, facts)
        why = "; ".join(f"{a['part']}: quoted Rs {a['quoted_price']:,.2f}, ask "
                        f"Rs {a['asking_price']:,.2f}" for a in facts["asks"])
        made += _new(session, request.id, vendor["supplier_id"], "counter", vendor["rfq_id"],
                     f"q{quote.id}", subject, body,
                     ist_date(now) + timedelta(days=settings(session)["reply_days"]),
                     f"Round {facts['round']}. {why}", now, origin,
                     asks={str(k): v for k, v in asks.items()})
    return made


def _order_messages(session, request, now) -> int:
    """The purchase order to send, then a follow-up when no date comes or a date is missed."""
    today, made = ist_date(now), 0
    wait = settings(session)["reply_days"]
    for po in read_cache.grouped(session, models.PurchaseOrder, "request_id").get(request.id, []):
        if purchasing.po_complete(session, po):
            continue
        state = purchasing.send_state(session, po)
        until = today + timedelta(days=wait)
        if state == "not_sent":
            letter = quotation.po_draft(session, po.id, session.get(models.User, po.issued_by))
            made += _new(session, request.id, po.supplier_id, "po", po.id, "",
                         letter["subject"], letter["body"], until,
                         f"{po.number}, approved and issued", now)
            continue
        vendor = letter_to = session.get(models.Supplier, po.supplier_id).name
        expected = purchasing.expected_date(session, po)
        sent = purchasing.sending_of(session, po.id)
        if expected < today:
            body = (f"Dear {vendor} team,\n\nOur purchase order {po.number} was due on "
                    f"{_day(expected)} and has not arrived in full.\n\nPlease tell us the "
                    f"date you will deliver the rest.\n\nThank you.")
            made += _new(session, request.id, po.supplier_id, "followup", po.id,
                         f"late{expected}", f"Overdue delivery: {po.number}", body, until,
                         f"{po.number} is {_n((today - expected).days, 'day')} late", now)
        elif state == "sent" and sent and (today - ist_date(sent.created_at)).days >= wait:
            body = (f"Dear {letter_to} team,\n\nPlease confirm the quantity and delivery date "
                    f"for our purchase order {po.number}.\n\nThank you.")
            made += _new(session, request.id, po.supplier_id, "followup", po.id, "date",
                         f"Please confirm {po.number}", body, until,
                         f"No delivery date yet for {po.number}", now)
    return made


def prepare(session: Session, request: models.Request, now: datetime, provider=None) -> int:
    """Writes whatever message is due next. Safe to run again."""
    stage = purchasing.stage(session, request)
    if stage == "to_quote":
        return _enquiries(session, request, now, provider)
    if stage in ("quoting", "to_award"):
        made = _reminders(session, request, now)
        if stage == "to_award":
            made += _counters(session, request, now, provider)
        return made
    if stage in ("on_order", "part_received"):
        return _order_messages(session, request, now)
    return 0


def _editable(session: Session, draft_id: int) -> models.SupplierDraft:
    draft = session.get(models.SupplierDraft, draft_id)
    if draft is None:
        raise AssistError("That draft does not exist.")
    if latest_drafts(session, draft.request_id)[_key(draft)].id != draft.id:
        raise InvalidTransition("This draft has changed. Refresh to see the newest one.")
    if draft_state(session, draft) == "sent":
        raise InvalidTransition("This message is already marked as sent.")
    if not still_wanted(session, draft):
        raise InvalidTransition("This message is no longer needed. Refresh the page.")
    return draft


def save(session: Session, draft_id: int, *, to: str, subject: str, body: str, reply_by: date,
         user: models.User, now: datetime) -> models.SupplierDraft:
    """A changed draft. It has to be confirmed again."""
    old = _editable(session, draft_id)
    to, subject, body = to.strip(), subject.strip(), body.strip()
    if to and ("@" not in to or " " in to):
        raise AssistError("Enter one email address.")
    if not subject or not body:
        raise AssistError("The subject and the message cannot be empty.")
    if reply_by < ist_date(now):
        raise AssistError("The reply-by date cannot be in the past.")
    supplier = session.get(models.Supplier, old.supplier_id)
    if to and to != (supplier.email or ""):
        supplier.email = to[:200]
    new = models.SupplierDraft(
        request_id=old.request_id, supplier_id=old.supplier_id, subject=subject[:200],
        body=body[:6000], reply_by=reply_by, why=old.why, origin=old.origin, user_id=user.id,
        created_at=now, kind=old.kind, ref_id=old.ref_id, tag=old.tag, asks=old.asks)
    session.add(new)
    session.flush()
    return new


def decide(session: Session, draft_id: int, decision: str, user: models.User,
           now: datetime) -> None:
    """Confirms the exact text of this draft, or leaves this vendor out."""
    draft = _editable(session, draft_id)
    if decision not in ("confirmed", "skipped"):
        raise AssistError("Confirm or skip.")
    if not acting(settings(session)):
        raise InvalidTransition("Automatic preparation is in trial, off or paused. An Admin "
                                "can switch it on.")
    if decision == "confirmed":
        if draft.reply_by < ist_date(now):
            raise AssistError("The reply-by date has passed. Edit the draft first.")
        if not session.get(models.Supplier, draft.supplier_id).email:
            raise AssistError("Add the vendor's email address first.")
    session.add(models.DraftDecision(draft_id=draft.id, decision=decision, user_id=user.id,
                                     created_at=now))
    session.flush()


def mark_sent(session: Session, draft_id: int, user: models.User, now: datetime) -> None:
    """The person sent it from their own mail. What that means depends on the message."""
    draft = _editable(session, draft_id)
    if draft_state(session, draft) != "ready":
        raise InvalidTransition("Confirm the message before marking it as sent.")
    if draft.kind == "enquiry":  # the vendor now counts as asked
        rfq = purchasing.send_rfq(session, draft.request_id, draft.supplier_id,
                                  max(draft.reply_by, ist_date(now)), user, now)
        negotiation.mark_rfq_sent(session, rfq.id, user, now)
    elif draft.kind == "counter":  # the round starts now, with the text as sent
        asks = {int(k): v for k, v in json.loads(draft.asks).items()}
        facts = negotiation.counter_facts(session, draft.ref_id, asks, now)
        row = negotiation.save_round(
            session, draft.ref_id, facts, {"subject": draft.subject, "body": draft.body},
            "model" if draft.origin == "ai" else "template", user, now)
        negotiation.mark_sent(session, row.id, user, now)
    elif draft.kind == "po":
        po_followup.mark_sent(session, draft.ref_id, user=user, now=now)
    session.add(models.DraftDecision(draft_id=draft.id, decision="sent", user_id=user.id,
                                     created_at=now))
    session.flush()


# ---------- the suggested offer ----------


def _replies(session: Session, request_id: int) -> list[tuple]:
    rfqs = read_cache.grouped(session, models.Rfq, "request_id").get(request_id, [])
    return [(rfq, purchasing._latest_quote(session, rfq.id)) for rfq in rfqs]


def _signature(replies: list[tuple]) -> str:
    text = ",".join(str(q.id) for _r, q in replies if q is not None)
    return hashlib.sha1(text.encode()).hexdigest()[:20]


def suggestion(session: Session, request_id: int) -> models.OfferSuggestion | None:
    rows = read_cache.grouped(session, models.OfferSuggestion, "request_id").get(request_id)
    if not rows or rows[-1].signature != _signature(_replies(session, request_id)):
        return None
    return rows[-1]


def _waiting_on_drafts(session: Session, request_id: int) -> bool:
    return any(d.kind == "enquiry" and state in ("to_confirm", "ready")
               for d, state in open_drafts(session, request_id))


def _splits(facts: dict) -> list[str]:
    """For a part no single offer covers: the cheapest offers that together do."""
    out = []
    for part in facts["parts"]:
        offers = part["offers"]
        if not offers or any(o["covers_qty"] for o in offers) \
                or sum(o["qty_offered"] for o in offers) < part["qty"]:
            continue
        left, takes = part["qty"], []
        for offer in sorted(offers, key=lambda o: (o["full_unit"], o["lead_time_days"])):
            take = min(left, offer["qty_offered"])
            takes.append(f"{take:,} from {offer['supplier']} ({offer['lead_time_days']} days)")
            left -= take
            if not left:
                break
        out.append(f"{part['name']}: no vendor offers all {part['qty']:,}. Split it: "
                   f"{' and '.join(takes)}.")
    return out


def suggest(session: Session, request: models.Request, now: datetime) -> bool:
    """Once every vendor has answered (or the reply date has passed), says which offer it
    suggests and why. Worked out from the offers by fixed rules, not by AI."""
    if purchasing.stage(session, request) not in ("quoting", "to_award"):
        return False
    replies = _replies(session, request.id)
    today = ist_date(now)
    if not any(q is not None and not q.declined for _r, q in replies):
        return False
    if any(q is None and r.reply_by >= today for r, q in replies) \
            or _waiting_on_drafts(session, request.id):
        return False
    if suggestion(session, request.id) is not None:
        return False
    facts = agent_facts.negotiation_facts(session, request.id, now)
    picks = [(p, p["recommended"]) for p in facts["parts"] if p["recommended"]]
    sentences = _splits(facts)
    if not picks and not sentences:
        return False
    first = picks[0][1]["supplier_id"] if picks else None
    for part, pick in picks:
        offers = [o for o in part["offers"] if o["covers_qty"]]
        chosen = next(o for o in offers if o["supplier_id"] == pick["supplier_id"])
        reason = (f"{part['name']}: {pick['supplier']} at Rs {pick['unit_price']:,.2f}, "
                  f"{pick['lead_time_days']} days. ")
        if len(offers) == 1:
            reason += "It is the only offer that covers the quantity."
        elif chosen.get("in_time") is False:
            reason += "No offer arrives by the date needed."
        elif chosen["full_unit"] == min(o["full_unit"] for o in offers):
            reason += (f"It is the lowest full cost, Rs {chosen['full_total']:,.2f} with "
                       "freight and tax, of the offers that cover the quantity.")
        else:
            reason += ("A cheaper offer was passed over because it arrives too late or the "
                       "vendor has a delivery or quality warning.")
        sentences.append(reason)
    text, origin = " ".join(sentences), "standard"
    session.add(models.OfferSuggestion(
        request_id=request.id,
        supplier_id=first or facts["parts"][0]["offers"][0]["supplier_id"],
        signature=_signature(replies), reason=text[:800], origin=origin, created_at=now))
    session.flush()
    return True


def sweep(session: Session, now: datetime, provider=None) -> int:
    """Everything that can be prepared now, one requisition at a time. Each is saved on its own,
    so a stop part way through repeats nothing."""
    if not preparing(settings(session)):
        return 0
    done = 0
    for request in list(session.scalars(select(models.Request).where(
            models.Request.status.in_(("requested", "ordered"))).order_by(models.Request.id))):
        try:
            changed = int(suggest(session, request, now))
            changed += prepare(session, request, now, provider)
            if changed:
                session.commit()
                done += changed
        except Exception:  # one bad record must not stop the rest
            session.rollback()
            logger.exception("Could not prepare request %s", request.id)
    return done


# ---------- where a requisition stands ----------


def _status(code: str, title: str, who: str | None = None, detail: str = "") -> dict:
    label = {"waiting": "Waiting for you", "send": "Ready to send",
             "reply": "Waiting for reply", "working": "Preparing", "stuck": "Stuck",
             "done": "Done", "trial": "Trial only", "coming": "On the way"}[code]
    return {"code": code, "label": label, "title": title, "who": who, "detail": detail}


def _n(count: int, word: str, many: str | None = None) -> str:
    return f"{count} {word if count == 1 else many or word + 's'}"


KIND_WORDS = {"enquiry": ("enquiry", "enquiries"), "counter": ("counter-offer", None),
              "reminder": ("reminder", None), "followup": ("delivery follow-up", None),
              "po": ("purchase order", None), "pochange": ("order change message", None)}


def _kinds(drafts: list) -> str:
    counts: dict[str, int] = {}
    for draft in drafts:
        counts[draft.kind] = counts.get(draft.kind, 0) + 1
    return " and ".join(_n(count, *KIND_WORDS[kind]) for kind, count in counts.items())


def status(session: Session, request: models.Request, now: datetime,
           stage: str | None = None) -> dict | None:
    """One line saying what happens next and who must do it."""
    stage = stage or purchasing.stage(session, request)
    today = ist_date(now)
    if stage in ("rejected", "cancelled"):
        return None
    if stage == "received" and not open_drafts(session, request.id):
        return _status("done", "All parts are received")
    if stage == "need_check":
        return _status("waiting", "Check that this quantity is needed", "Procurement")
    if stage == "awaiting_approval":
        return _status("waiting", "Approve the vendor choice", "Purchase Manager")
    if stage == "to_order":
        return _status("waiting", "Issue the purchase order", "Procurement")
    setting = settings(session)
    drafts = open_drafts(session, request.id)
    confirm = [d for d, state in drafts if state == "to_confirm"]
    ready = sum(state == "ready" for _d, state in drafts)
    if confirm:
        what = _kinds(confirm)
        if not acting(setting):
            return _status("trial", f"{what} prepared, nothing can be confirmed yet", "Admin")
        return _status("waiting", f"Confirm {what}", "Procurement")
    if ready:
        return _status("send", f"Send {_n(ready, 'email')} and mark as sent", "Procurement")
    if stage in ("on_order", "part_received"):
        orders = read_cache.grouped(session, models.PurchaseOrder, "request_id") \
            .get(request.id, [])
        states = [purchasing.send_state(session, po) for po in orders
                  if not purchasing.po_complete(session, po)]
        if "not_sent" in states:
            return _status("send", "Send the purchase order to the vendor", "Procurement")
        if "sent" in states:
            return _status("reply", "Waiting for the vendor's delivery date", "Procurement")
        return _status("coming", "Waiting for the parts to arrive", "Stores")
    replies = _replies(session, request.id)
    missing = [r for r, q in replies if q is None]
    overdue = [r for r in missing if r.reply_by < today]
    if overdue:
        return _status("waiting", f"{_n(len(overdue), 'reply', 'replies')} overdue: record it "
                       "or follow up", "Procurement")
    if missing:
        return _status("reply", f"Waiting for {_n(len(missing), 'reply', 'replies')}",
                       "Procurement")
    if stage == "to_award":
        return _status("waiting", "Choose the vendor", "Procurement")
    if replies:
        return _status("stuck", "Every vendor asked has declined", "Procurement")
    if drafts:
        return _status("stuck", "Every draft was skipped: ask a vendor yourself",
                       "Procurement")
    if preparing(setting):
        if candidates(session, request, now):
            return _status("working", "Preparing the enquiry drafts")
        return _status("stuck", "No approved vendor for these parts", "Procurement")
    return _status("waiting", "Ask vendors for quotes", "Procurement")


# ---------- what one requisition shows ----------


def activity(session: Session, request: models.Request) -> list[dict]:
    """What has happened, read from the records."""
    users = {u.id: u.name for u in session.scalars(select(models.User))}
    names = {s.id: s.name for s in session.scalars(select(models.Supplier))}
    found = [(request.created_at, "Requisition raised", users.get(request.requested_by))]
    rows = read_cache.grouped(session, models.SupplierDraft, "request_id").get(request.id, [])
    written: dict[datetime, int] = {}
    for row in rows:
        if row.user_id is None:
            written[row.created_at] = written.get(row.created_at, 0) + 1
        else:
            found.append((row.created_at, f"Draft to {names[row.supplier_id]} edited",
                          users[row.user_id]))
        decision = _decision(session, row.id)
        if decision is not None:
            what = {"confirmed": "confirmed", "sent": "marked as sent"}.get(
                decision.decision, "skipped")
            kind = KIND_WORDS[row.kind][0]
            found.append((decision.created_at,
                          f"{kind.capitalize()} to {names[row.supplier_id]} {what}",
                          users[decision.user_id]))
    found += [(when, f"{_n(count, 'draft')} prepared", None)
              for when, count in written.items()]
    for rfq, quote in _replies(session, request.id):
        found.append((rfq.sent_at, f"Enquiry to {names[rfq.supplier_id]} sent",
                      users[rfq.sent_by]))
        if quote is not None:
            what = "declined" if quote.declined else "reply recorded"
            found.append((quote.received_at, f"{names[rfq.supplier_id]}: {what}",
                          users[quote.user_id]))
    for row in read_cache.grouped(session, models.OfferSuggestion, "request_id") \
            .get(request.id, []):
        found.append((row.created_at, "Offer suggested", None))
    for award in read_cache.grouped(session, models.Award, "request_id").get(request.id, []):
        found.append((award.submitted_at, "Vendor choice submitted", users[award.submitted_by]))
        for decision in read_cache.grouped(session, models.AwardDecision, "award_id") \
                .get(award.id, []):
            found.append((decision.created_at, f"Vendor choice {decision.decision}",
                          users[decision.user_id]))
    for po in read_cache.grouped(session, models.PurchaseOrder, "request_id") \
            .get(request.id, []):
        found.append((po.issued_at, f"{po.number} issued", users[po.issued_by]))
    found.sort(key=lambda e: e[0])
    return [{"at": at, "what": what, "who": who} for at, what, who in found]


def view(session: Session, request: models.Request, now: datetime, stage: str) -> dict:
    setting = settings(session)
    names = {s.id: s for s in session.scalars(select(models.Supplier))}
    users = {u.id: u.name for u in session.scalars(select(models.User))}
    drafts = []
    for draft, state in open_drafts(session, request.id):
        decision = _decision(session, draft.id)
        drafts.append({
            "id": draft.id, "supplier_id": draft.supplier_id, "kind": draft.kind,
            "supplier": names[draft.supplier_id].name,
            "to": names[draft.supplier_id].email or "", "subject": draft.subject,
            "body": draft.body, "reply_by": draft.reply_by, "why": draft.why,
            "origin": draft.origin, "edited_by": users.get(draft.user_id), "state": state,
            "confirmed_by": (users[decision.user_id]
                             if decision is not None and decision.decision == "confirmed"
                             else None)})
    offer = suggestion(session, request.id)
    return {
        "mode": setting["mode"], "paused": setting["paused"], "can_act": acting(setting),
        "status": status(session, request, now, stage), "drafts": drafts,
        "suggestion": None if offer is None or stage not in ("quoting", "to_award") else {
            "supplier_id": offer.supplier_id,
            "supplier": names[offer.supplier_id].name, "reason": offer.reason,
            "origin": offer.origin},
        "activity": activity(session, request)}
