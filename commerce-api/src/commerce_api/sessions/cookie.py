"""The signed cookie that holds the session ID."""

import hashlib
import hmac

from fastapi import Response

from commerce_api.sessions.store import SESSION_TTL_SECONDS
from commerce_api.settings import Settings

COOKIE_NAME = "cartwise_session"


def keyed_hash(purpose: str, value: str, secret: str) -> str:
    """Hash a value with the secret; the purpose keeps hashes of different uses apart."""
    return hmac.new(secret.encode(), f"{purpose}:{value}".encode(), hashlib.sha256).hexdigest()


def sign(session_id: str, secret: str) -> str:
    return f"{session_id}.{keyed_hash('session', session_id, secret)}"


def verify(cookie: str, secret: str) -> str | None:
    """Return the session ID, or None when the cookie was not signed with this secret."""
    session_id = cookie.partition(".")[0]
    # As bytes, because compare_digest refuses text with other than ASCII characters.
    if hmac.compare_digest(sign(session_id, secret).encode(), cookie.encode()):
        return session_id
    return None


def set_session_cookie(response: Response, session_id: str, settings: Settings) -> None:
    response.set_cookie(
        COOKIE_NAME,
        sign(session_id, settings.session_secret.get_secret_value()),
        max_age=SESSION_TTL_SECONDS,
        httponly=True,
        samesite="lax",
        secure=settings.app_env == "production",
    )


def clear_session_cookie(response: Response, settings: Settings) -> None:
    response.delete_cookie(
        COOKIE_NAME, httponly=True, samesite="lax", secure=settings.app_env == "production"
    )
