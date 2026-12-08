"""Why a request was raised (SPEC: Request purpose)."""

from __future__ import annotations

from sqlalchemy import select
from sqlalchemy.orm import Session

from app import models


def request_purpose(session: Session, request: models.Request) -> dict[str, str | int | None]:
    order = session.scalar(
        select(models.Order)
        .join(models.OrderRequest, models.OrderRequest.order_id == models.Order.id)
        .where(models.OrderRequest.request_id == request.id)
    )
    if order is not None:
        return {"text": f"For {order.number} · {order.customer}", "order_number": order.number,
                "order_id": order.id}
    if request.source == "product" and request.product_id is not None:
        product = session.get(models.Product, request.product_id)
        return {"text": f"Production · {product.name}", "order_number": None, "order_id": None}
    return {"text": "Restock to keep minimum", "order_number": None, "order_id": None}
