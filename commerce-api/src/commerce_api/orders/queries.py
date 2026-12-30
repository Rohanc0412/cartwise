"""Reads the orders of a session."""

from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from commerce_api.inventory.holds import owned_by
from commerce_api.models import Checkout, Order, OrderItem
from commerce_api.orders.schemas import OrderDetail, OrderedItem


async def get_order(session: AsyncSession, order_id: UUID, session_id: str) -> OrderDetail | None:
    """Return the order; None when there is none, or when it belongs to another session."""
    # Through the checkout, because orders.session_hash does not follow a sign-in.
    order = await session.scalar(
        select(Order)
        .join(Checkout, Checkout.id == Order.checkout_id)
        .where(Order.id == order_id, owned_by(session_id))
    )
    if order is None:
        return None
    items = await session.scalars(
        select(OrderItem)
        .where(OrderItem.order_id == order_id)
        .order_by(OrderItem.title, OrderItem.product_id)
    )
    return OrderDetail.model_validate(
        {
            "order_id": order.id,
            "status": order.status,
            "items": [
                OrderedItem(
                    product_id=item.product_id,
                    title=item.title,
                    image_url=item.image_url,
                    quantity=item.quantity,
                    unit_price=item.unit_price,
                    line_total=item.unit_price * item.quantity,
                )
                for item in items
            ],
            "total": order.total,
            "shipping_address": order.shipping_address,
            "created_at": order.created_at,
        }
    )
