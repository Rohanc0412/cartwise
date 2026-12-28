"""What the cart reads from Postgres: Redis holds only product IDs and quantities."""

from collections.abc import Iterable, Mapping
from decimal import Decimal

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from commerce_api.cart.schemas import Cart, CartItem
from commerce_api.catalog.queries import FIRST_IMAGE, stock_status
from commerce_api.models import Inventory, Product


async def get_available(session: AsyncSession, product_ids: Iterable[str]) -> dict[str, int]:
    """Return the stock of the products that exist; one without an inventory row has none."""
    rows = await session.execute(
        select(Product.id, func.coalesce(Inventory.available, 0))
        .outerjoin(Inventory, Inventory.product_id == Product.id)
        .where(Product.id.in_(product_ids))
    )
    return dict(rows.all())


async def price_cart(session: AsyncSession, quantities: Mapping[str, int]) -> Cart:
    """Add the current data of the products. Products that left the catalog are not shown."""
    items: list[CartItem] = []
    if quantities:
        rows = await session.execute(
            select(
                Product.id,
                Product.title,
                Product.price,
                FIRST_IMAGE,
                func.coalesce(Inventory.available, 0),
            )
            .outerjoin(Inventory, Inventory.product_id == Product.id)
            .where(Product.id.in_(quantities))
            # A hash has no order, and the items must not jump around between two requests.
            .order_by(Product.title, Product.id)
        )
        items = [
            CartItem(
                product_id=product_id,
                title=title,
                price=price,
                image_url=image_url,
                stock_status=stock_status(available),
                quantity=quantities[product_id],
                line_total=price * quantities[product_id],
            )
            for product_id, title, price, image_url, available in rows
        ]
    for_sale = [item for item in items if item.stock_status != "sold_out"]
    return Cart(
        items=for_sale,
        sold_out_items=[item for item in items if item.stock_status == "sold_out"],
        subtotal=sum((item.line_total for item in for_sale), Decimal("0.00")),
    )
