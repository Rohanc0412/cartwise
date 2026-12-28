"""Sessions of visitors, and signing in as a sample shopper."""

import asyncio
import socket
from collections.abc import Callable, Iterator
from http.cookies import Morsel, SimpleCookie

import asyncpg
import pytest
from commerce_api.main import create_app
from commerce_api.sessions.cookie import COOKIE_NAME, sign
from commerce_api.sessions.store import (
    SESSION_TTL_SECONDS,
    SessionConflictError,
    SessionData,
    SessionStore,
    add_rotation_hook,
    hash_session_id,
)
from commerce_api.settings import Settings
from fastapi import FastAPI
from fastapi.testclient import TestClient
from httpx2 import Response
from redis import Redis
from redis.asyncio import Redis as AsyncRedis

SECRET = "a-secret-of-the-tests-with-32-characters"  # noqa: S105

# The pipelines choose the sample shoppers; here they are given. NINE is not one of them.
SHOPPERS = """
INSERT INTO shoppers (id) SELECT 'REVIEWER_R' || n FROM generate_series(1, 6) n;
INSERT INTO shoppers (id) VALUES ('REVIEWER_NINE');
INSERT INTO sample_shoppers (position, shopper_id, display_name, top_categories)
SELECT n, 'REVIEWER_R' || n, 'Shopper ' || n,
    CASE WHEN n % 2 = 0 THEN ARRAY['Tools', 'Lab'] ELSE ARRAY['Safety'] END
FROM generate_series(6, 1, -1) n;
"""


@pytest.fixture(scope="session")
def shopper_settings(new_database: Callable[[str], Settings], redis_url: str) -> Settings:
    settings = new_database("shoppers")
    url = settings.database_url.set(drivername="postgresql")

    async def load() -> None:
        connection = await asyncpg.connect(url.render_as_string(hide_password=False))
        await connection.execute(SHOPPERS)
        await connection.close()

    asyncio.run(load())
    with Redis.from_url(redis_url) as redis:
        address = redis.connection_pool.connection_kwargs
    return settings.model_copy(
        update={
            "redis_host": address["host"],
            "redis_port": address["port"],
            "session_secret": type(settings.session_secret)(SECRET),
        }
    )


@pytest.fixture
def redis(redis_url: str) -> Iterator[Redis]:
    with Redis.from_url(redis_url, decode_responses=True) as redis:
        redis.flushdb()
        yield redis


@pytest.fixture
def app(shopper_settings: Settings, redis: Redis) -> FastAPI:  # noqa: ARG001
    return create_app(shopper_settings)


@pytest.fixture
def visitor(app: FastAPI) -> Iterator[TestClient]:
    """A browser that keeps its cookies."""
    with TestClient(app, raise_server_exceptions=False) as client:
        yield client


def cookie_of(response: Response) -> Morsel[str]:
    """The only cookie that an answer sets."""
    (header,) = response.headers.get_list("set-cookie")
    return SimpleCookie(header)[COOKIE_NAME]


def session_id(client: TestClient) -> str:
    return client.cookies[COOKIE_NAME].split(".")[0]


def first_shopper(client: TestClient) -> str:
    shopper_id = client.get("/auth/sample-shoppers").json()["items"][0]["id"]
    assert isinstance(shopper_id, str)
    return shopper_id


def sign_in(client: TestClient) -> Response:
    return client.post("/auth/sign-in", json={"shopper_id": first_shopper(client)})


def test_a_visitor_gets_a_guest_session_in_a_protected_cookie(visitor: TestClient) -> None:
    response = visitor.get("/auth/me")

    assert response.status_code == 200
    assert response.json() == {"shopper": None}
    assert response.headers["cache-control"] == "no-store"
    cookie = cookie_of(response)
    assert cookie["httponly"] is True
    assert cookie["samesite"].lower() == "lax"
    assert cookie["path"] == "/"
    assert cookie["max-age"] == str(SESSION_TTL_SECONDS) == "604800"
    assert not cookie["domain"]
    assert not cookie["secure"]


def test_the_cookie_is_secure_in_production(shopper_settings: Settings, redis: Redis) -> None:  # noqa: ARG001
    production = shopper_settings.model_copy(update={"app_env": "production"})
    with TestClient(create_app(production), base_url="https://testserver") as client:
        assert cookie_of(client.get("/auth/me"))["secure"] is True
        sign_in(client)
        assert cookie_of(client.post("/auth/sign-out"))["secure"] is True


def test_the_session_stays_the_same_between_requests(visitor: TestClient, redis: Redis) -> None:
    visitor.get("/auth/me")
    second = visitor.get("/auth/me")

    assert "set-cookie" not in second.headers
    assert len(redis.keys("session:*")) == 1


def test_redis_holds_only_the_hash_of_the_session_id_for_7_days(
    visitor: TestClient, redis: Redis
) -> None:
    for signed_in in (False, True):
        if signed_in:
            sign_in(visitor)
        else:
            visitor.get("/auth/me")
        current = session_id(visitor)
        (key,) = redis.keys("session:*")
        assert key == f"session:{hash_session_id(current)}"
        assert current not in key
        assert current not in str(redis.get(key))
        assert SESSION_TTL_SECONDS - 60 < redis.ttl(key) <= SESSION_TTL_SECONDS


def _change_id(value: str) -> str:
    return ("A" if value[0] != "A" else "B") + value[1:]


def _change_signature(value: str) -> str:
    return value[:-1] + ("0" if value[-1] != "0" else "1")


@pytest.mark.parametrize(
    "tamper",
    [
        _change_id,
        _change_signature,
        lambda value: value.split(".")[0],
        lambda value: value.split(".")[0] + ".",
        lambda value: sign(value.split(".")[0], "another-secret"),
        lambda _value: ".",
        lambda _value: "",
        lambda value: value + "\u00e9",
    ],
    ids=["id", "signature", "unsigned", "empty-signature", "other-secret", "dot", "empty", "utf-8"],
)
def test_a_tampered_cookie_is_rejected(visitor: TestClient, tamper: Callable[[str], str]) -> None:
    sign_in(visitor)
    good = visitor.cookies[COOKIE_NAME]
    visitor.cookies.clear()

    header = f"{COOKIE_NAME}={tamper(good)}".encode()
    response = visitor.get("/auth/me", headers={b"Cookie": header})

    assert response.json() == {"shopper": None}
    assert cookie_of(response).value.split(".")[0] != good.split(".")[0]


def test_an_expired_session_gets_a_new_id(visitor: TestClient, redis: Redis) -> None:
    visitor.get("/auth/me")
    old = session_id(visitor)
    redis.flushdb()

    visitor.get("/auth/me")

    # Keeping the ID would let an attacker plant one that they know.
    assert session_id(visitor) != old


def test_unreadable_session_data_counts_as_no_session(visitor: TestClient, redis: Redis) -> None:
    visitor.get("/auth/me")
    (key,) = redis.keys("session:*")
    redis.set(key, "{")

    assert cookie_of(visitor.get("/auth/me")).value


def test_sample_shoppers_come_from_the_table_in_order(visitor: TestClient, redis: Redis) -> None:
    response = visitor.get("/auth/sample-shoppers")

    assert response.status_code == 200
    items = response.json()["items"]
    assert [item["display_name"] for item in items] == [f"Shopper {n}" for n in range(1, 7)]
    assert [item["top_categories"] for item in items] == [["Safety"], ["Tools", "Lab"]] * 3
    assert len({item["id"] for item in items}) == 6
    assert all(set(item) == {"id", "display_name", "top_categories"} for item in items)
    assert "set-cookie" not in response.headers
    assert redis.keys() == []


def test_without_sample_shoppers_the_answer_says_what_to_run(
    new_database: Callable[[str], Settings],
    shopper_settings: Settings,
    caplog: pytest.LogCaptureFixture,
) -> None:
    empty = shopper_settings.model_copy(
        update={"postgres_db": new_database("no_shoppers").postgres_db}
    )
    with TestClient(create_app(empty)) as client:
        answers = [
            client.get("/auth/sample-shoppers"),
            client.post("/auth/sign-in", json={"shopper_id": "nobody"}),
        ]

    for answer in answers:
        assert answer.status_code == 503
        assert answer.json()["error"]["code"] == "no_sample_shoppers"
        assert "make sample-shoppers" in answer.json()["error"]["message"]
    warnings = [record for record in caplog.records if record.levelname == "WARNING"]
    assert ["make sample-shoppers" in record.getMessage() for record in warnings] == [True, True]


def test_real_reviewer_ids_never_leave_the_api(visitor: TestClient) -> None:
    answers = [visitor.get("/auth/sample-shoppers"), sign_in(visitor), visitor.get("/auth/me")]

    for answer in answers:
        assert answer.status_code == 200
        assert "REVIEWER" not in answer.text


def test_sign_in_attaches_the_shopper_and_rotates_the_session(
    visitor: TestClient, redis: Redis
) -> None:
    visitor.get("/auth/me")
    old_cookie, old_id = visitor.cookies[COOKIE_NAME], session_id(visitor)
    shopper = visitor.get("/auth/sample-shoppers").json()["items"][0]

    response = visitor.post("/auth/sign-in", json={"shopper_id": shopper["id"]})

    assert response.status_code == 200
    assert response.json() == {"shopper": shopper}
    cookie = cookie_of(response)
    assert cookie["httponly"] is True
    assert cookie["samesite"].lower() == "lax"
    assert session_id(visitor) != old_id
    assert visitor.get("/auth/me").json() == {"shopper": shopper}
    assert not redis.exists(f"session:{hash_session_id(old_id)}")
    # Someone who knew the old cookie does not become the shopper.
    visitor.cookies.clear()
    old = visitor.get("/auth/me", headers={"Cookie": f"{COOKIE_NAME}={old_cookie}"})
    assert old.json() == {"shopper": None}


def test_each_hook_runs_once_per_sign_in(app: FastAPI, visitor: TestClient) -> None:
    calls: list[tuple[str, str, str]] = []

    async def on_session_rotated(old_id: str, new_id: str) -> None:
        calls.append(("first", old_id, new_id))

    async def second_hook(old_id: str, new_id: str) -> None:
        calls.append(("second", old_id, new_id))

    add_rotation_hook(app, on_session_rotated)
    add_rotation_hook(app, second_hook)
    visitor.get("/auth/me")
    guest = session_id(visitor)
    assert calls == []

    sign_in(visitor)
    shopper = session_id(visitor)
    assert calls == [("first", guest, shopper), ("second", guest, shopper)]

    # Changing the shopper is a sign-in too; reading and signing out are not.
    calls.clear()
    sign_in(visitor)
    assert calls == [
        ("first", shopper, session_id(visitor)),
        ("second", shopper, session_id(visitor)),
    ]
    calls.clear()
    visitor.get("/auth/me")
    visitor.post("/auth/sign-out")
    assert calls == []


def test_the_first_request_of_a_visitor_can_be_a_sign_in(app: FastAPI, visitor: TestClient) -> None:
    calls: list[tuple[str, str]] = []

    async def on_session_rotated(old_id: str, new_id: str) -> None:
        calls.append((old_id, new_id))

    add_rotation_hook(app, on_session_rotated)

    cookie_of(sign_in(visitor))  # Exactly one cookie.

    assert [new_id for _, new_id in calls] == [session_id(visitor)]


def test_a_failing_hook_leaves_the_old_session(app: FastAPI, visitor: TestClient) -> None:
    async def on_session_rotated(_old_id: str, _new_id: str) -> None:
        raise RuntimeError("the cart cannot be moved")

    add_rotation_hook(app, on_session_rotated)
    visitor.get("/auth/me")
    old = visitor.cookies[COOKIE_NAME]

    response = sign_in(visitor)

    assert response.status_code == 500
    assert "set-cookie" not in response.headers
    again = visitor.get("/auth/me")
    assert visitor.cookies[COOKIE_NAME] == old
    assert "set-cookie" not in again.headers
    assert again.json() == {"shopper": None}


async def test_only_one_of_two_simultaneous_sign_ins_rotates_a_session(
    redis: Redis,  # noqa: ARG001
    redis_url: str,
) -> None:
    calls: list[tuple[str, str]] = []

    async def on_session_rotated(old_id: str, new_id: str) -> None:
        calls.append((old_id, new_id))

    async with AsyncRedis.from_url(redis_url, decode_responses=True) as client:
        store = SessionStore(client, [on_session_rotated])
        session = await store.create()
        results = await asyncio.gather(
            *(store.rotate(session, SessionData()) for _ in range(2)), return_exceptions=True
        )

    assert sum(isinstance(result, SessionConflictError) for result in results) == 1
    assert len(calls) == 1


@pytest.mark.parametrize("shopper_id", ["nobody", "REVIEWER_R1", "REVIEWER_NINE", ""])
def test_only_sample_shoppers_can_sign_in(visitor: TestClient, shopper_id: str) -> None:
    visitor.get("/auth/me")
    before = session_id(visitor)

    response = visitor.post("/auth/sign-in", json={"shopper_id": shopper_id})

    assert response.status_code == 404
    assert response.json()["error"]["code"] == "shopper_not_found"
    assert session_id(visitor) == before


def test_sign_out_clears_the_cookie_and_the_session(visitor: TestClient, redis: Redis) -> None:
    sign_in(visitor)
    old_cookie = visitor.cookies[COOKIE_NAME]

    response = visitor.post("/auth/sign-out")

    assert response.status_code == 204
    cookie = cookie_of(response)
    assert (cookie.value, cookie["max-age"], cookie["path"]) == ("", "0", "/")
    assert COOKIE_NAME not in visitor.cookies
    assert redis.keys("session:*") == []
    again = visitor.get("/auth/me", headers={"Cookie": f"{COOKIE_NAME}={old_cookie}"})
    assert again.json() == {"shopper": None}


def test_sign_out_without_a_session_is_fine(visitor: TestClient, redis: Redis) -> None:
    assert visitor.post("/auth/sign-out").status_code == 204
    assert redis.keys("session:*") == []


def test_sessions_answer_503_without_redis(shopper_settings: Settings) -> None:
    with socket.create_server(("127.0.0.1", 0)) as server:
        port = server.getsockname()[1]  # Free again, so that nothing listens there.
    broken = shopper_settings.model_copy(update={"redis_host": "127.0.0.1", "redis_port": port})
    with TestClient(create_app(broken)) as client:
        response = client.get("/auth/me")
        products = client.get("/products")
        shoppers = client.get("/auth/sample-shoppers")

    assert response.status_code == 503
    assert response.json()["error"]["code"] == "redis_unavailable"
    assert products.status_code == 200
    assert shoppers.status_code == 200
