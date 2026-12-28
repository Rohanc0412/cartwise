"""Carts in Redis: one hash per session, from product ID to quantity.

A sign-in moves the cart to a new session ID. If the sign-in fails after that, the visitor keeps the
old ID, and a retry gets yet another new one. So the merge leaves a pointer from the old session to
the moved cart, and every script follows it. Requests that were on their way during the sign-in
reach the right cart in the same way.
"""

from collections.abc import Mapping
from dataclasses import dataclass

from redis.asyncio import Redis

from commerce_api.sessions.store import hash_session_id

CART_TTL_SECONDS = 7 * 24 * 60 * 60

# KEYS: the cart of the session, its pointer. One pointer is enough: the merge renews it.
_FOLLOW = "local cart = redis.call('GET', KEYS[2]) or KEYS[1]\n"

_READ = _FOLLOW + "return redis.call('HGETALL', cart)"

# ARGV: product, quantity, limit, TTL, 1 to add to the quantity or 0 to replace it.
_PUT = (
    _FOLLOW
    + """
local before = tonumber(redis.call('HGET', cart, ARGV[1]))
local wanted = tonumber(ARGV[2])
if ARGV[5] == '1' then
    wanted = wanted + (before or 0)
elseif not before then
    return false
end
local quantity = math.min(wanted, tonumber(ARGV[3]))
redis.call('HSET', cart, ARGV[1], quantity)
redis.call('EXPIRE', cart, ARGV[4])
return {quantity, wanted}
"""
)

# ARGV: product, TTL
_REMOVE = (
    _FOLLOW
    + """
redis.call('HDEL', cart, ARGV[1])
redis.call('EXPIRE', cart, ARGV[2])
"""
)

# KEYS[3]: the mark of the order. ARGV: TTL, then pairs of product and quantity.
_TAKE_OUT = (
    _FOLLOW
    + """
if not redis.call('SET', KEYS[3], 1, 'NX', 'EX', ARGV[1]) then return end
for i = 2, #ARGV, 2 do
    local before = tonumber(redis.call('HGET', cart, ARGV[i]))
    if before and before > tonumber(ARGV[i + 1]) then
        redis.call('HSET', cart, ARGV[i], before - tonumber(ARGV[i + 1]))
    elseif before then
        redis.call('HDEL', cart, ARGV[i])
    end
end
"""
)

# KEYS[3]: the cart of the new session. ARGV: TTL, default limit, then pairs of product and limit.
_MERGE = (
    _FOLLOW
    + """
local target = KEYS[3]
redis.call('SET', KEYS[2], target, 'EX', ARGV[1])
if cart == target then return end
local limits = {}
for i = 3, #ARGV, 2 do limits[ARGV[i]] = tonumber(ARGV[i + 1]) end
local items = redis.call('HGETALL', cart)
for i = 1, #items, 2 do
    local product = items[i]
    local sum = tonumber(items[i + 1]) + (tonumber(redis.call('HGET', target, product)) or 0)
    local quantity = math.min(sum, limits[product] or tonumber(ARGV[2]))
    if quantity > 0 then
        redis.call('HSET', target, product, quantity)
    else
        redis.call('HDEL', target, product)
    end
end
redis.call('DEL', cart)
redis.call('EXPIRE', target, ARGV[1])
"""
)


@dataclass(frozen=True)
class Stored:
    """The quantity now in the cart, and the one that the visitor wanted."""

    quantity: int
    wanted: int


class CartStore:
    """Every method is one script, so simultaneous requests cannot lose a change."""

    def __init__(self, redis: Redis) -> None:
        self._read = redis.register_script(_READ)
        self._put = redis.register_script(_PUT)
        self._remove = redis.register_script(_REMOVE)
        self._take_out = redis.register_script(_TAKE_OUT)
        self._merge = redis.register_script(_MERGE)

    async def read(self, session_id: str) -> dict[str, int]:
        flat = await self._read(keys=_keys(session_id))
        return {
            product: int(quantity) for product, quantity in zip(flat[::2], flat[1::2], strict=True)
        }

    async def add(self, session_id: str, product_id: str, quantity: int, limit: int) -> Stored:
        """Add to the quantity in the cart; the result is at most the limit, which is above 0."""
        args: list[str | int] = [product_id, quantity, limit, CART_TTL_SECONDS, 1]
        return Stored(*await self._put(keys=_keys(session_id), args=args))

    async def update(
        self, session_id: str, product_id: str, quantity: int, limit: int
    ) -> Stored | None:
        """Replace the quantity; None when the product is not in the cart."""
        args: list[str | int] = [product_id, quantity, limit, CART_TTL_SECONDS, 0]
        result = await self._put(keys=_keys(session_id), args=args)
        return None if result is None else Stored(*result)

    async def remove(self, session_id: str, product_id: str) -> None:
        await self._remove(keys=_keys(session_id), args=[product_id, CART_TTL_SECONDS])

    async def take_out(self, session_id: str, order_id: str, quantities: Mapping[str, int]) -> None:
        """Remove the units of an order; what else is in the cart stays.

        Only the first call for an order has an effect. Its mark lasts longer than the idempotency
        key, so a replay never removes what the shopper added after the order.
        """
        args: list[str | int] = [CART_TTL_SECONDS]
        for product_id, quantity in quantities.items():
            args += [product_id, quantity]
        await self._take_out(keys=[*_keys(session_id), f"cart-ordered:{order_id}"], args=args)

    async def merge(
        self, old_id: str, new_id: str, limits: Mapping[str, int], default_limit: int
    ) -> None:
        """Move the cart of the old session into the cart of the new one, and delete the old cart.

        Quantities of the same product are added, up to its limit; a limit of 0 drops the product.
        The default is for a product that was added after the limits were read.
        A second call changes nothing. A call with another new ID moves the cart there.
        """
        args: list[str | int] = [CART_TTL_SECONDS, default_limit]
        for product_id, limit in limits.items():
            args += [product_id, limit]
        await self._merge(keys=[*_keys(old_id), _keys(new_id)[0]], args=args)


def _keys(session_id: str) -> list[str]:
    hashed = hash_session_id(session_id)
    return [f"cart:{hashed}", f"cart-moved:{hashed}"]
