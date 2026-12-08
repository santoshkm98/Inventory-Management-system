"""Email. Development writes each email to the log (the console sink); when
STORES_SMTP_HOST is set the email goes through that server instead.

Sending never raises: a broken mail server must not stop a stock movement or a request.
"""

from __future__ import annotations

import logging
import smtplib
from email.message import EmailMessage
from pathlib import Path

from app import config

logger = logging.getLogger("stores.mail")

TEMPLATE = Path(__file__).resolve().parent.parent / "templates" / "notification_email.txt"


def render(subject: str, message: str) -> str:
    return TEMPLATE.read_text(encoding="utf-8").format(subject=subject, message=message)


def send(to: str, subject: str, message: str) -> None:
    host = config.smtp_host()
    if host is None:
        logger.info("EMAIL to=%s\n%s", to, render(subject, message))
        return
    email = EmailMessage()
    email["From"] = config.smtp_from()
    email["To"] = to
    email["Subject"] = subject
    email.set_content(message)
    try:
        with smtplib.SMTP(host, config.smtp_port(), timeout=10) as server:
            user = config.smtp_user()
            if user:
                server.starttls()
                server.login(user, config.smtp_password() or "")
            server.send_message(email)
    except Exception as error:  # email problems must never stop the work
        logger.error("EMAIL to %s could not be sent: %s", to, type(error).__name__)
