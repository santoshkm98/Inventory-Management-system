"""Response shapes for the notification routes."""

from __future__ import annotations

import datetime as dt

from pydantic import BaseModel


class NotificationRow(BaseModel):
    id: int
    type: str
    message: str
    ref_type: str | None
    ref_id: int | None
    read: bool
    created_at: dt.datetime


class NotificationList(BaseModel):
    items: list[NotificationRow]
    total: int
    page: int
    page_size: int
    unread: int


class MarkedRead(BaseModel):
    updated: int
