"""Runs the preparing step in the background: shortly after anything is saved, and on a timer so
that passed reply dates are noticed. One thread, so nothing is prepared twice. Progress is in
the database, so a restart carries on where it stopped.

STORES_ASSIST_SECONDS sets the timer (default 20). 0 switches the background run off.
"""

from __future__ import annotations

import logging
import os
import threading

from . import db
from .ai.provider import build_provider
from .services import assist, market, substitution
from .timeutil import now_ist

logger = logging.getLogger("stores.assist")

_wake = threading.Event()


def seconds() -> int:
    try:
        return int(os.environ.get("STORES_ASSIST_SECONDS", "20"))
    except ValueError:
        return 20


def wake() -> None:
    """Something was saved: look again now."""
    _wake.set()


def _market() -> None:
    """Once a day, read the free sources for the watched parts' materials."""
    if not market.daily_on():
        return
    from .routers.market import checking

    with db.new_session() as session:
        if not market.due(session, now_ist()) or not checking.acquire(blocking=False):
            return
        try:
            market.check(session, now_ist(), build_provider())
            session.commit()
        finally:
            checking.release()


def _loop(stop: threading.Event, every: int) -> None:
    while not stop.is_set():
        _wake.wait(every)
        _wake.clear()
        if stop.is_set():
            return
        try:
            with db.new_session() as session:
                assist.sweep(session, now_ist(), build_provider())
                substitution.sweep(session, now_ist())
            _market()
        except Exception:
            logger.exception("The background run failed; it will try again")


def start() -> threading.Event | None:
    every = seconds()
    if every <= 0:
        return None
    stop = threading.Event()
    threading.Thread(target=_loop, args=(stop, every), daemon=True, name="assist").start()
    wake()
    return stop
