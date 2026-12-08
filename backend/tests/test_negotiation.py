"""Quotation files, target prices and negotiation rounds (SPEC 7.4).

Uses the same known data as test_purchasing: REQ-1001 is 500 x MP-2, which Alder Polymers or
Brightline Components can supply. The model is always a scripted fake.
"""

from __future__ import annotations

import json
from email.message import EmailMessage

import pytest
from sqlalchemy import func, select

from app import db, models
from app.routers import assistant
from app.services import negotiation, quote_files
from tests.test_ai_agent import Scripted, say
from tests.test_purchasing import (
    ALDER,
    BRIGHT,
    ask,
    award,
    quote,
    request_id,
    rfq_of,
    two_quotes,
    workspace,
)

# ---------- reading files ----------


def test_a_text_file_is_read_and_tidied():
    got = quote_files.extract("quote.txt", b"Price   Rs 10.50\r\n\r\n\r\n\r\nLead 14 days")
    assert got["text"] == "Price Rs 10.50\n\nLead 14 days"
    assert got["cut"] is False


def eml(body="We offer Rs 10.50 each.", html=None, attach=None) -> bytes:
    message = EmailMessage()
    message["Subject"] = "Our quotation"
    message.set_content(body)
    if html:
        message.set_content(html, subtype="html")
    if attach:
        message.add_attachment(attach[1], maintype="application", subtype="octet-stream",
                               filename=attach[0])
    return message.as_bytes()


def test_an_email_file_gives_its_subject_and_body():
    text = quote_files.extract("reply.eml", eml())["text"]
    assert "Subject: Our quotation" in text and "Rs 10.50" in text


def test_an_html_email_is_read_as_words_without_scripts():
    html = "<p>Price <b>Rs 12</b></p><script>steal()</script>"
    text = quote_files.extract("reply.eml", eml(html=html))["text"]
    assert "Price Rs 12" in text and "steal" not in text


def test_attachments_that_are_not_read_are_named():
    text = quote_files.extract("reply.eml", eml(attach=("prices.xlsx", b"x")))["text"]
    assert "Attachment not read: prices.xlsx" in text


def test_a_pdf_without_the_library_says_what_to_do(monkeypatch):
    monkeypatch.setattr(quote_files, "_pdf_reader", lambda: None)
    with pytest.raises(quote_files.FileProblem, match="pip install pypdf"):
        quote_files.extract("quote.pdf", b"%PDF-1.4")


def test_a_pdf_with_text_is_read_and_a_scan_is_refused(monkeypatch):
    def reader_for(text):
        class Page:
            def extract_text(self):
                return text

        class Reader:
            def __init__(self, _stream):
                self.pages = [Page()]

        return lambda: Reader

    monkeypatch.setattr(quote_files, "_pdf_reader", reader_for("Rs 11.00 each"))
    assert quote_files.extract("q.pdf", b"%PDF")["text"] == "Rs 11.00 each"
    monkeypatch.setattr(quote_files, "_pdf_reader", reader_for(""))
    with pytest.raises(quote_files.FileProblem, match="scanned"):
        quote_files.extract("q.pdf", b"%PDF")


@pytest.mark.parametrize("name,data", [("q.docx", b"x"), ("q.txt", b""), ("", b"x"),
                                       ("q.txt", b"x" * (5 * 1024 * 1024 + 1))])
def test_unusable_files_are_refused(name, data):
    with pytest.raises(quote_files.FileProblem):
        quote_files.extract(name, data)


def upload(world, name="quote.txt", data=b"Rs 10.50 each", role="procurement"):
    ask(world, ALDER)
    return world.client.post(f"/api/purchasing/rfqs/{rfq_of(world, ALDER)}/upload",
                             headers=world.headers(role),
                             files={"file": (name, data, "text/plain")})


def test_uploading_returns_the_text_and_saves_nothing(shop):
    response = upload(shop)
    assert response.status_code == 200, response.text
    assert response.json()["text"] == "Rs 10.50 each"
    with db.new_session() as session:
        assert session.scalar(select(func.count()).select_from(models.Quote)) == 0


@pytest.mark.parametrize("role", ["admin", "purchase_manager", "store_manager", "viewer"])
def test_only_the_buyer_uploads(shop, role):
    assert upload(shop, role=role).status_code == 403


def test_a_bad_upload_says_why(shop):
    response = upload(shop, name="quote.docx")
    assert response.status_code == 422 and ".pdf" in response.json()["detail"]


# ---------- marking the request for quotation sent ----------


def test_the_buyer_marks_an_rfq_sent_once(shop):
    ask(shop, ALDER)
    assert workspace(shop)["rfqs"][0]["marked_sent_at"] is None
    url = f"/api/purchasing/rfqs/{rfq_of(shop, ALDER)}/sent"
    assert shop.post(url, {}, role="store_manager").status_code == 403
    body = shop.post(url, {}, role="procurement").json()
    assert body["rfqs"][0]["marked_sent_at"]
    assert shop.post(url, {}, role="procurement").status_code == 409


# ---------- targets and the next move ----------


@pytest.mark.parametrize("quoted,target,expected", [
    (10.3, 10.0, "above"), (10.2, 10.0, "in_line"), (9.8, 10.0, "in_line"),
    (9.7, 10.0, "below"), (10.0, None, "no_reference")])
def test_a_quote_is_above_below_or_in_line(quoted, target, expected):
    assert negotiation.position_of(quoted, target) == expected


def test_the_target_is_the_lowest_of_the_last_price_and_other_quotes():
    paid = {"unit_price": 9.5, "effective_date": "2026-10-01"}
    target, evidence = negotiation.target_for(paid, [("B", 9.0), ("C", 11.0)])
    assert target == 9.0 and evidence[0] == "B quoted 9.0"
    assert negotiation.target_for(None, []) == (None, [])


def test_the_first_ask_is_the_target_then_half_way_never_below_85_percent():
    assert negotiation.suggested_ask(10.0, 9.0, 0) == 9.0
    assert negotiation.suggested_ask(10.0, 9.0, 1) == 9.5
    assert negotiation.suggested_ask(10.0, 5.0, 0) == 8.5
    assert negotiation.suggested_ask(10.0, 9.9, 0) is None


def overview(world, role="procurement"):
    response = world.get(f"/api/purchasing/{request_id()}/negotiation", role=role)
    assert response.status_code == 200, response.text
    return response.json()


def vendor(world, name):
    return next(v for v in overview(world)["vendors"] if v["supplier"] == name)


def test_the_dearer_vendor_gets_a_counter_and_the_cheaper_is_accepted(shop):
    two_quotes(shop, alder=10.0, bright=9.0)
    alder, bright = vendor(shop, ALDER), vendor(shop, BRIGHT)
    assert (alder["lines"][0]["target"], alder["lines"][0]["position"],
            alder["lines"][0]["suggested_ask"], alder["next_move"]) == (
        9.0, "above", 9.0, "counter")
    assert bright["next_move"] == "accept"


def test_one_quote_with_no_past_price_has_nothing_to_compare_with(shop):
    ask(shop, ALDER)
    quote(shop, ALDER, 10.0)
    assert vendor(shop, ALDER)["next_move"] == "no_reference"


# ---------- rounds ----------


def use(world, *replies):
    model = Scripted(*[say(r if isinstance(r, str) else json.dumps(r)) for r in replies])
    world.client.app.dependency_overrides[assistant.get_provider] = lambda: model
    return model


def no_model(world):
    world.client.app.dependency_overrides[assistant.get_provider] = lambda: None


def counter(world, price=9.0, name=ALDER, role="procurement"):
    line = workspace(world)["lines"][0]["id"]
    return world.post(f"/api/purchasing/rfqs/{rfq_of(world, name)}/counter",
                      {"asks": {str(line): price}}, role=role)


def mark(world, round_id, role="procurement"):
    return world.post(f"/api/purchasing/counters/{round_id}/sent", {}, role=role)


LETTER = {"subject": "Price for REQ-1001",
          "body": "Dear team, you quoted 10.0 for 500 units. Could you offer 9.0?"}


def test_the_model_words_the_counter_and_it_waits_to_be_sent(shop):
    two_quotes(shop, alder=10.0, bright=9.0)
    model = use(shop, LETTER)
    response = counter(shop)
    assert response.status_code == 201, response.text
    body = response.json()
    assert (body["number"], body["written_by"], body["note"]) == (1, "model", None)
    assert vendor(shop, ALDER)["next_move"] == "send"
    assert "request_line_id" not in model.calls[0]["messages"][0]["content"]
    # the other vendor is never named to the model or in the letter
    assert BRIGHT not in model.calls[0]["messages"][0]["content"]


def test_without_a_model_the_standard_letter_is_used(shop):
    two_quotes(shop, alder=10.0, bright=9.0)
    no_model(shop)
    body = counter(shop).json()
    assert body["written_by"] == "template"
    assert "could you offer Rs 9.0" in body["body"] and BRIGHT not in body["body"]


def test_a_letter_with_made_up_figures_is_replaced_by_the_standard_one(shop):
    two_quotes(shop, alder=10.0, bright=9.0)
    invented = {"subject": "Price", "body": "Could you offer 7.25?"}
    use(shop, invented, invented)
    body = counter(shop).json()
    assert body["written_by"] == "template" and "7.25" not in body["body"]


def test_a_letter_that_names_another_vendor_is_not_used(shop):
    two_quotes(shop, alder=10.0, bright=9.0)
    use(shop, {"subject": "Price", "body": f"{BRIGHT} offered 9.0. Can you match 9.0?"})
    body = counter(shop).json()
    assert body["written_by"] == "template" and BRIGHT not in body["body"]


@pytest.mark.parametrize("price", [0, -1, 10.0, 12.0])
def test_a_counter_must_ask_for_less_than_was_quoted(shop, price):
    two_quotes(shop, alder=10.0, bright=9.0)
    no_model(shop)
    assert counter(shop, price).status_code == 422


@pytest.mark.parametrize("role,expected", [
    ("procurement", 201), ("purchase_manager", 201), ("admin", 403), ("store_manager", 403),
    ("viewer", 403)])
def test_who_can_draft_a_counter(shop, role, expected):
    two_quotes(shop, alder=10.0, bright=9.0)
    no_model(shop)
    assert counter(shop, role=role).status_code == expected


def test_only_the_buyer_marks_it_sent_and_only_once(shop):
    two_quotes(shop, alder=10.0, bright=9.0)
    no_model(shop)
    round_id = counter(shop).json()["round_id"]
    assert mark(shop, round_id, role="purchase_manager").status_code == 403
    assert mark(shop, round_id).status_code == 200
    assert mark(shop, round_id).status_code == 409
    assert vendor(shop, ALDER)["next_move"] == "waiting"
    assert counter(shop).status_code == 409  # one counter is out at a time


def test_a_redrafted_counter_replaces_the_unsent_one(shop):
    two_quotes(shop, alder=10.0, bright=9.0)
    no_model(shop)
    first = counter(shop, 9.0).json()["round_id"]
    counter(shop, 9.2)
    assert mark(shop, first).status_code == 409
    rounds = vendor(shop, ALDER)["rounds"]
    assert [(r["number"], r["status"], r["asks"][0]["asking_price"]) for r in rounds] == [
        (1, "draft", 9.2)]


def test_the_reply_is_measured_against_what_was_asked(shop):
    two_quotes(shop, alder=10.0, bright=9.0)
    no_model(shop)
    mark(shop, counter(shop, 9.0).json()["round_id"])
    quote(shop, ALDER, 9.5, lead=14)
    got = vendor(shop, ALDER)
    ask_row = got["rounds"][0]["asks"][0]
    assert got["rounds"][0]["status"] == "answered"
    assert (ask_row["asking_price"], ask_row["replied_price"], ask_row["moved_pct"]) == (
        9.0, 9.5, 5.0)
    assert got["next_move"] == "counter"
    assert got["lines"][0]["suggested_ask"] == 9.25  # half way between 9.5 and 9.0


def test_a_vendor_who_hardly_moves_is_not_chased_again(shop):
    two_quotes(shop, alder=10.0, bright=9.0)
    no_model(shop)
    mark(shop, counter(shop, 9.0).json()["round_id"])
    quote(shop, ALDER, 9.99, lead=14)
    assert vendor(shop, ALDER)["next_move"] == "stop"


def test_negotiating_stops_after_three_rounds(shop):
    two_quotes(shop, alder=12.0, bright=9.0)
    no_model(shop)
    for price in (11.0, 10.5, 10.0):
        current = vendor(shop, ALDER)["lines"][0]["quoted"]
        assert current > price - 0.01
        mark(shop, counter(shop, price - 1).json()["round_id"])
        quote(shop, ALDER, price, lead=14)
    got = vendor(shop, ALDER)
    assert len(got["rounds"]) == 3 and got["next_move"] == "stop"


def test_negotiation_ends_once_the_award_is_sent(shop):
    two_quotes(shop, alder=10.0, bright=9.0)
    no_model(shop)
    award(shop, BRIGHT)
    assert counter(shop).status_code == 409


def test_negotiating_never_awards_orders_or_changes_a_quote(shop):
    two_quotes(shop, alder=10.0, bright=9.0)
    no_model(shop)

    def totals():
        with db.new_session() as session:
            return [session.scalar(select(func.count()).select_from(t)) for t in (
                models.Quote, models.Award, models.PurchaseOrder)]

    before = totals()
    mark(shop, counter(shop).json()["round_id"])
    assert totals() == before


def test_rounds_are_never_edited(shop):
    two_quotes(shop, alder=10.0, bright=9.0)
    no_model(shop)
    counter(shop)
    with db.new_session() as session:
        row = session.scalars(select(models.NegotiationRound)).first()
        row.body = "changed"
        with pytest.raises(models.RecordProtectedError):
            session.commit()
