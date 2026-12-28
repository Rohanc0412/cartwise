"""Endpoints for the session of a visitor. There are no passwords: signing in picks a shopper."""

from http import HTTPStatus
from typing import Annotated

from fastapi import APIRouter, Depends, Request, Response

from commerce_api.db import SessionDep
from commerce_api.errors import ApiError, error_doc
from commerce_api.sessions.cookie import (
    COOKIE_NAME,
    clear_session_cookie,
    keyed_hash,
    set_session_cookie,
    verify,
)
from commerce_api.sessions.schemas import Me, SampleShoppers, Shopper, SignIn
from commerce_api.sessions.shoppers import (
    NO_SAMPLE_SHOPPERS,
    SampleShopper,
    get_sample_shoppers,
)
from commerce_api.sessions.store import (
    SessionConflictError,
    SessionData,
    SessionStore,
    VisitorSession,
)
from commerce_api.settings import Settings

PUBLIC_ID_LENGTH = 16

REDIS_UNAVAILABLE = error_doc(
    HTTPStatus.SERVICE_UNAVAILABLE, "redis_unavailable", "Redis does not answer"
)
SHOPPER_NOT_FOUND = error_doc(
    HTTPStatus.NOT_FOUND, "shopper_not_found", "No sample shopper has this id"
)
SESSION_CHANGED = error_doc(
    HTTPStatus.CONFLICT, "session_changed", "The session changed during the sign-in"
)
INVALID_REQUEST = error_doc(
    HTTPStatus.UNPROCESSABLE_ENTITY, "invalid_request", "shopper_id: Field required"
)


def not_stored(response: Response) -> None:
    """Keep answers about one visitor out of every cache."""
    response.headers["Cache-Control"] = "no-store"


router = APIRouter(
    prefix="/auth",
    tags=["sessions"],
    dependencies=[Depends(not_stored)],
    responses=REDIS_UNAVAILABLE,
)


def get_settings(request: Request) -> Settings:
    settings: Settings = request.app.state.settings
    return settings


def get_store(request: Request) -> SessionStore:
    store: SessionStore = request.app.state.session_store
    return store


type SettingsDep = Annotated[Settings, Depends(get_settings)]
type StoreDep = Annotated[SessionStore, Depends(get_store)]


async def get_known_visitor(
    request: Request, settings: SettingsDep, store: StoreDep
) -> VisitorSession | None:
    """Return the session of the cookie; None when there is none, or it is forged or expired."""
    cookie = request.cookies.get(COOKIE_NAME, "")
    session_id = verify(cookie, settings.session_secret.get_secret_value())
    return None if session_id is None else await store.load(session_id)


type KnownVisitorDep = Annotated[VisitorSession | None, Depends(get_known_visitor)]


async def get_visitor(
    known: KnownVisitorDep, settings: SettingsDep, store: StoreDep, response: Response
) -> VisitorSession:
    """Return the session of the visitor, and start one for a new visitor.

    The cookie is set only when its ID is new. Renewing it in every answer would let a slow answer
    bring back the old ID after a sign-in.
    """
    if known is not None:
        return known
    session = await store.create()
    set_session_cookie(response, session.id, settings)
    return session


type VisitorDep = Annotated[VisitorSession, Depends(get_visitor)]


def _public(shopper: SampleShopper, settings: Settings) -> Shopper:
    # The dataset is public, so a hash without the secret could be traced back to the reviewer.
    secret = settings.session_secret.get_secret_value()
    return Shopper(
        id=keyed_hash("shopper", shopper.reviewer_id, secret)[:PUBLIC_ID_LENGTH],
        display_name=shopper.display_name,
        top_categories=shopper.top_categories,
    )


@router.get("/sample-shoppers", responses=error_doc(*NO_SAMPLE_SHOPPERS))
async def list_sample_shoppers(session: SessionDep, settings: SettingsDep) -> SampleShoppers:
    """List the shoppers that a visitor can sign in as."""
    shoppers = await get_sample_shoppers(session)
    return SampleShoppers(items=[_public(shopper, settings) for shopper in shoppers])


@router.post("/sign-in", responses=SHOPPER_NOT_FOUND | SESSION_CHANGED | INVALID_REQUEST)
async def sign_in(
    body: SignIn,
    known: KnownVisitorDep,
    session: SessionDep,
    store: StoreDep,
    settings: SettingsDep,
    response: Response,
) -> Me:
    """Continue the session as a sample shopper, under a new session ID."""
    for shopper in await get_sample_shoppers(session):
        public = _public(shopper, settings)
        if public.id == body.shopper_id:
            break
    else:
        raise ApiError(HTTPStatus.NOT_FOUND, "shopper_not_found", "No sample shopper has this id")
    # Not VisitorDep, so that the answer sets only one cookie.
    visitor = known or await store.create()
    # Returns the connection to the pool: a hook that needs one must not wait for this request.
    await session.close()
    try:
        rotated = await store.rotate(visitor, SessionData(shopper=shopper))
    except SessionConflictError as error:
        raise ApiError(
            HTTPStatus.CONFLICT, "session_changed", "The session changed during the sign-in"
        ) from error
    set_session_cookie(response, rotated.id, settings)
    return Me(shopper=public)


@router.post("/sign-out", status_code=HTTPStatus.NO_CONTENT)
async def sign_out(
    known: KnownVisitorDep, store: StoreDep, settings: SettingsDep, response: Response
) -> None:
    """End the session; the next request starts a new one as a guest."""
    if known is not None:
        await store.delete(known.id)
    clear_session_cookie(response, settings)


@router.get("/me")
async def get_me(visitor: VisitorDep, settings: SettingsDep) -> Me:
    """Tell who the visitor is; a new visitor gets a session as a guest."""
    shopper = visitor.data.shopper
    return Me(shopper=None if shopper is None else _public(shopper, settings))
