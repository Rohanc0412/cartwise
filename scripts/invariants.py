"""Check the stock in Postgres; exit with 1 when a rule of docs/decisions/0001 is broken.

The table stock_adjustments records the initial stock and every later change that is not a
reservation, so this also notices a change of stock that bypassed the inventory module.
"""

import asyncio
import sys

import asyncpg
from commerce_api.settings import Settings

SHOWN = 20

# One statement, so that all numbers are from the same moment while shoppers buy.
# Until there are orders, the sold units are those of the confirmed checkouts.
STOCK = """
SELECT p.id, coalesce(i.available, 0) AS available, coalesce(i.reserved, 0) AS reserved,
    coalesce(h.held, 0) AS held, coalesce(h.sold, 0) AS sold,
    coalesce(a.adjusted, 0) AS adjusted
FROM products p
LEFT JOIN inventory i ON i.product_id = p.id
LEFT JOIN (
    SELECT product_id,
        sum(quantity) FILTER (WHERE status = 'created') AS held,
        sum(quantity) FILTER (WHERE status = 'confirmed') AS sold
    FROM holds JOIN checkouts ON checkouts.id = checkout_id
    GROUP BY product_id
) h ON h.product_id = p.id
LEFT JOIN (
    SELECT product_id, sum(delta) AS adjusted FROM stock_adjustments GROUP BY product_id
) a ON a.product_id = p.id
ORDER BY p.id
"""
EXPIRED = """
SELECT id, expires_at FROM checkouts WHERE status = 'created' AND expires_at <= now()
ORDER BY expires_at
"""


async def find_violations(connection: asyncpg.Connection) -> list[str]:
    """Return a line for every broken rule."""
    found = []
    for product_id, available, reserved, held, sold, adjusted in await connection.fetch(STOCK):
        if available + reserved + sold != adjusted:
            found.append(
                f"{product_id}: available {available} + reserved {reserved} + sold {sold}"
                f" = {available + reserved + sold}, but the adjustments add up to {adjusted}"
            )
        if reserved != held:
            found.append(f"{product_id}: reserved is {reserved}, but active holds have {held}")
    for checkout_id, expires_at in await connection.fetch(EXPIRED):
        found.append(
            f"checkout {checkout_id}: its holds are active but expired at {expires_at:%F %T %Z}"
            " (a running commerce-api releases them within HOLD_SWEEP_SECONDS)"
        )
    return found


async def _check() -> tuple[int, list[str]]:
    url = Settings().database_url.set(drivername="postgresql")
    connection = await asyncpg.connect(url.render_as_string(hide_password=False))
    try:
        products = await connection.fetchval("SELECT count(*) FROM products")
        return products, await find_violations(connection)
    finally:
        await connection.close()


def main() -> int:
    try:
        products, violations = asyncio.run(_check())
    except asyncpg.UndefinedTableError as error:
        print(f"{error}; run make migrate first")
        return 1
    except OSError as error:
        print(f"Postgres does not answer; run make infra-up first: {error}")
        return 1
    for violation in violations[:SHOWN]:
        print(violation)
    if violations:
        print(f"FAILED: {len(violations):,} violations in {products:,} products")
        return 1
    print(f"OK: the stock of {products:,} products adds up, and no active hold is expired")
    return 0


if __name__ == "__main__":
    sys.exit(main())
