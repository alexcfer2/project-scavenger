"""No request may be bigger than it has any reason to be. Runs before anything else, login included."""

from __future__ import annotations

import json

DEFAULT = 2 * 1024 * 1024
LARGER = {"/api/v1/speed/up": 33 * 1024 * 1024, "/api/v1/backup/upload": 101 * 1024 * 1024}


class BodyLimit:
    def __init__(self, app):  # noqa: ANN001
        self.app = app

    async def __call__(self, scope, receive, send) -> None:  # noqa: ANN001
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        limit = LARGER.get(scope["path"], DEFAULT)
        said = next((v for k, v in scope["headers"] if k == b"content-length"), b"0")
        if not said.isdigit() or int(said) > limit:
            body = json.dumps({"detail": "That's too big."}).encode()
            await send({"type": "http.response.start", "status": 413, "headers": [
                (b"content-type", b"application/json"), (b"content-length", str(len(body)).encode()),
                (b"connection", b"close")]})
            await send({"type": "http.response.body", "body": body})
            return
        seen = 0

        async def counted() -> dict:
            nonlocal seen
            message = await receive()
            seen += len(message.get("body", b""))
            return {"type": "http.disconnect"} if seen > limit else message  # it lied, or didn't say: hang up

        await self.app(scope, counted, send)
