"""Tells the client how long the server worked on a request."""

import time

from starlette.datastructures import MutableHeaders
from starlette.types import ASGIApp, Message, Receive, Scope, Send

RESPONSE_TIME_HEADER = "X-Response-Time-Ms"


class ResponseTimeMiddleware:
    """Add a header with the milliseconds until the answer started, also to errors."""

    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        started = time.perf_counter()

        async def send_with_time(message: Message) -> None:
            if message["type"] == "http.response.start":
                elapsed = (time.perf_counter() - started) * 1000
                MutableHeaders(scope=message)[RESPONSE_TIME_HEADER] = f"{elapsed:.1f}"
            await send(message)

        await self.app(scope, receive, send_with_time)
