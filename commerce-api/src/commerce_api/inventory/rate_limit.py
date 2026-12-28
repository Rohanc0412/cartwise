"""How often a session may start a checkout: a counter in Redis per session and minute."""

from redis.asyncio import Redis

from commerce_api.sessions.store import hash_session_id

WINDOW_SECONDS = 60

# One script, so that a crash cannot leave a counter that never ends.
_COUNT = """
local count = redis.call('INCR', KEYS[1])
if count == 1 then redis.call('EXPIRE', KEYS[1], ARGV[1]) end
return {count, redis.call('TTL', KEYS[1])}
"""


async def seconds_to_wait(redis: Redis, session_id: str, most: int) -> int:
    """Count a call. Return 0 when it is allowed, or else the seconds until the next one is."""
    key = f"rate:checkout-holds:{hash_session_id(session_id)}"
    count, ttl = await redis.register_script(_COUNT)(keys=[key], args=[WINDOW_SECONDS])
    return 0 if count <= most else max(ttl, 1)
