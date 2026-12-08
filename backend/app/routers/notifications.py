from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import func, select, update
from sqlalchemy.orm import Session

from app import models
from app.db import get_session
from app.deps import require
from app.schemas import notifications as schemas

router = APIRouter(prefix="/api/notifications", tags=["notifications"])


def _unread(session: Session, user: models.User) -> int:
    return int(session.scalar(
        select(func.count()).select_from(models.Notification)
        .where(models.Notification.user_id == user.id, models.Notification.read.is_(False))))


@router.get("", response_model=schemas.NotificationList)
def list_notifications(
    unread: bool = False,
    page: int = Query(1, ge=1),
    page_size: int = Query(20, ge=1, le=100),
    user: models.User = Depends(require("view")),
    session: Session = Depends(get_session),
) -> schemas.NotificationList:
    query = select(models.Notification).where(models.Notification.user_id == user.id)
    if unread:
        query = query.where(models.Notification.read.is_(False))
    total = session.scalar(select(func.count()).select_from(query.subquery()))
    rows = session.scalars(
        query.order_by(models.Notification.created_at.desc(), models.Notification.id.desc())
        .offset((page - 1) * page_size).limit(page_size)).all()
    return schemas.NotificationList(
        items=[schemas.NotificationRow(
            id=n.id, type=n.type, message=n.message, ref_type=n.ref_type, ref_id=n.ref_id,
            read=n.read, created_at=n.created_at) for n in rows],
        total=int(total), page=page, page_size=page_size, unread=_unread(session, user))


@router.post("/read-all", response_model=schemas.MarkedRead)
def mark_all_read(
    user: models.User = Depends(require("view")),
    session: Session = Depends(get_session),
) -> schemas.MarkedRead:
    result = session.execute(
        update(models.Notification)
        .where(models.Notification.user_id == user.id, models.Notification.read.is_(False))
        .values(read=True))
    session.commit()
    return schemas.MarkedRead(updated=result.rowcount)


@router.post("/{notification_id}/read", response_model=schemas.NotificationRow)
def mark_read(
    notification_id: int,
    user: models.User = Depends(require("view")),
    session: Session = Depends(get_session),
) -> schemas.NotificationRow:
    note = session.get(models.Notification, notification_id)
    if note is None or note.user_id != user.id:
        raise HTTPException(404, detail="Notification not found.")
    note.read = True
    session.commit()
    return schemas.NotificationRow(
        id=note.id, type=note.type, message=note.message, ref_type=note.ref_type,
        ref_id=note.ref_id, read=note.read, created_at=note.created_at)
