"""Sessions in Redis, and the hooks that move the data of other modules to a new session ID."""

import hashlib
import secrets
from collections.abc import Awaitable, Callable, Sequence
from dataclasses import dataclass

from fastapi import FastAPI
from pydantic import BaseModel, ValidationError
from redis.asyncio import Redis
from redis.exceptions import ResponseError

from commerce_api.sessions.shoppers import SampleShopper

SESSION_TTL_SECONDS = 7 * 24 * 60 * 60

# on_session_rotated(old_id, new_id)
type RotationHook = Callable[[str, str], Awaitable[None]]


def add_rotation_hook(app: FastAPI, on_session_rotated: RotationHook) -> None:
    """Call on_session_rotated(old_id, new_id) once in every sign-in, before it is answered.

    The hooks run in the order they were added. When one raises, the sign-in fails and the visitor
    keeps the old session, but what earlier hooks did stays. The IDs give access to the session:
    a hook may store only their hash_session_id().
    """
    app.state.rotation_hooks.append(on_session_rotated)


def hash_session_id(session_id: str) -> str:
    """The only form of a session ID that may be stored, in Redis or in Postgres."""
    return hashlib.sha256(session_id.encode()).hexdigest()


class SessionData(BaseModel):
    """What Redis stores for a session; a guest has no shopper."""

    shopper: SampleShopper | None = None


@dataclass(frozen=True)
class VisitorSession:
    id: str
    data: SessionData


class SessionConflictError(Exception):
    """The session ended, or another request replaced its ID."""


class SessionStore:
    def __init__(self, redis: Redis, rotation_hooks: Sequence[RotationHook]) -> None:
        self._redis = redis
        self._rotation_hooks = rotation_hooks

    async def create(self) -> VisitorSession:
        """Start the session of a guest."""
        session = VisitorSession(_new_id(), SessionData())
        await self._save(session)
        return session

    async def load(self, session_id: str) -> VisitorSession | None:
        stored = await self._redis.get(_key(session_id))
        if stored is None:
            return None
        try:
            return VisitorSession(session_id, SessionData.model_validate_json(stored))
        except ValidationError:  # Written by another version of the API.
            return None

    async def rotate(self, session: VisitorSession, data: SessionData) -> VisitorSession:
        """Move the session to a new ID with new data, and run the hooks."""
        rotated = VisitorSession(_new_id(), data)
        old_key, new_key = _key(session.id), _key(rotated.id)
        try:
            # Atomic, so only one of several simultaneous sign-ins gets the session.
            await self._redis.rename(old_key, new_key)
        except ResponseError as error:
            raise SessionConflictError from error
        try:
            for on_session_rotated in self._rotation_hooks:
                await on_session_rotated(session.id, rotated.id)
            await self._save(rotated)
        except Exception:
            await self._redis.rename(new_key, old_key)
            raise
        return rotated

    async def delete(self, session_id: str) -> None:
        await self._redis.delete(_key(session_id))

    async def _save(self, session: VisitorSession) -> None:
        await self._redis.set(
            _key(session.id), session.data.model_dump_json(), ex=SESSION_TTL_SECONDS
        )


def _new_id() -> str:
    return secrets.token_urlsafe(32)


def _key(session_id: str) -> str:
    return f"session:{hash_session_id(session_id)}"
