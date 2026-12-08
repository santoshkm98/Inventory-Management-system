"""Email: the console sink in development, SMTP when it is configured."""

from __future__ import annotations

import logging

import pytest

from app import config
from app.services import mailer


class FakeSMTP:
    """Records what would have been sent. One instance per connection."""

    sent: list = []
    calls: list = []
    fail = False

    def __init__(self, host, port, timeout=None):
        if FakeSMTP.fail:
            raise OSError("connection refused")
        FakeSMTP.calls.append(("connect", host, port))

    def __enter__(self):
        return self

    def __exit__(self, *_exc):
        return False

    def starttls(self):
        FakeSMTP.calls.append(("starttls",))

    def login(self, user, password):
        FakeSMTP.calls.append(("login", user, password))

    def send_message(self, message):
        FakeSMTP.sent.append(message)


@pytest.fixture()
def smtp(monkeypatch):
    FakeSMTP.sent, FakeSMTP.calls, FakeSMTP.fail = [], [], False
    monkeypatch.setattr(mailer.smtplib, "SMTP", FakeSMTP)
    monkeypatch.setenv("STORES_SMTP_HOST", "mail.example.test")
    return FakeSMTP


@pytest.fixture(autouse=True)
def clean_environment(monkeypatch):
    for name in ("STORES_SMTP_HOST", "STORES_SMTP_PORT", "STORES_SMTP_FROM",
                 "STORES_SMTP_USER", "STORES_SMTP_PASSWORD"):
        monkeypatch.delenv(name, raising=False)


def test_the_message_uses_the_template():
    assert mailer.render("Item low", "Hood panel is low.") == (
        "Subject: Item low\n\nHood panel is low.\n")


def test_without_smtp_the_console_sink_logs_the_email(caplog):
    caplog.set_level(logging.INFO, logger="stores.mail")
    mailer.send("alex.morgan@example.test", "Item low", "Hood panel is low.")
    records = [r for r in caplog.records if r.name == "stores.mail"]
    assert len(records) == 1
    assert records[0].getMessage() == (
        "EMAIL to=alex.morgan@example.test\nSubject: Item low\n\nHood panel is low.\n")


def test_smtp_settings_have_safe_defaults():
    assert config.smtp_host() is None
    assert config.smtp_port() == 25
    assert config.smtp_from() == "stores@example.test"
    assert config.smtp_user() is None


def test_with_smtp_the_email_is_sent_through_the_server(smtp, monkeypatch, caplog):
    caplog.set_level(logging.INFO, logger="stores.mail")
    monkeypatch.setenv("STORES_SMTP_PORT", "2525")
    monkeypatch.setenv("STORES_SMTP_FROM", "alerts@example.test")
    mailer.send("sam.rivera@example.test", "New request", "REQ-1005 raised.")
    assert smtp.calls == [("connect", "mail.example.test", 2525)]
    (message,) = smtp.sent
    assert message["To"] == "sam.rivera@example.test"
    assert message["From"] == "alerts@example.test"
    assert message["Subject"] == "New request"
    assert message.get_content().strip() == "REQ-1005 raised."
    assert not [r for r in caplog.records if r.name == "stores.mail" and "EMAIL to=" in r.msg]


def test_with_a_smtp_user_it_signs_in_securely(smtp, monkeypatch):
    monkeypatch.setenv("STORES_SMTP_USER", "mailer")
    monkeypatch.setenv("STORES_SMTP_PASSWORD", "pw-123")
    mailer.send("sam.rivera@example.test", "Subject", "Body")
    assert smtp.calls == [("connect", "mail.example.test", 25), ("starttls",),
                          ("login", "mailer", "pw-123")]


def test_a_failing_server_never_raises_and_never_logs_the_password(smtp, monkeypatch, caplog):
    caplog.set_level(logging.INFO, logger="stores.mail")
    monkeypatch.setenv("STORES_SMTP_USER", "mailer")
    monkeypatch.setenv("STORES_SMTP_PASSWORD", "pw-123")
    smtp.fail = True
    mailer.send("sam.rivera@example.test", "Subject", "Body")
    errors = [r for r in caplog.records if r.name == "stores.mail" and r.levelno >= logging.ERROR]
    assert len(errors) == 1
    assert "sam.rivera@example.test" in errors[0].getMessage()
    assert "pw-123" not in caplog.text
