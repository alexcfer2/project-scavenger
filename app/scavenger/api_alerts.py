"""For Home Assistant: what's different from the design, what's worth a look, and the internet speed. Nothing else.

Read with a key that can only read this. Only a hash of it is stored. It's handed over once, inside a code that also
says where Scavenger is and which certificate to expect, so the two can trust each other without anyone
comparing fingerprints.
"""

import base64
import hashlib
import json
import secrets
from collections.abc import Callable
from datetime import timedelta
from typing import Annotated

from fastapi import FastAPI, Header, HTTPException, Request
from pydantic import BaseModel, Field
from sqlalchemy import select

from . import __version__
from .auth import RateLimiter
from .discovery.scan import Scanner
from .model import design as designs
from .model.graph import build_graph
from .model.insights import insights, summarise
from .model.store import ApiKey, SpeedTest, now

NEWS = ("missing", "unexpected", "misplaced", "rule")  # not your own plans, nor what couldn't be checked
MAX_KEYS = 10


class KeyIn(BaseModel):
    name: str = Field(default="Home Assistant", min_length=1, max_length=40)


def _hash(key: str) -> str:
    return hashlib.sha256(key.encode()).hexdigest()


def news(s, scan: dict) -> dict:  # noqa: ANN001
    graph = build_graph(s)
    summary = summarise(s, graph)
    d = designs.current(s)
    found = designs.findings(s, {**graph, "network_names": summary["network_details"]}, d) if d else []
    noticed = [i for i in insights(s, graph, limit=50) if i["level"] in ("action", "worth_a_look")]
    if d:  # the design already says what's missing or new
        noticed = [i for i in noticed if i["rule"] not in ("health-off", "new-devices")]
    tests = select(SpeedTest).where(SpeedTest.kind == "internet").order_by(SpeedTest.at.desc()).limit(1)
    test = s.scalars(tests).first()
    return {"version": __version__,
            "internet": {"down": test.down, "up": test.up, "at": test.at} if test else None,
            "devices": summary["devices"], "checked_at": scan.get("last_finished"),
            "design": d is not None,
            "differences": [{"key": f["key"], "kind": f["state"], "title": f["title"], "explanation": f["explanation"]}
                            for f in found if f["state"] in NEWS],
            "alerts": [{"key": i["rule"], "kind": i["level"], "title": i["title"], "explanation": i["explanation"]}
                       for i in noticed]}


def add_routes(app: FastAPI, scanner: Scanner, signed_in: list, secure: dict, client: Callable) -> None:
    sessions, limiter = scanner.engine.sessions, RateLimiter(limit=20)

    def listing() -> dict:
        with sessions() as s:
            rows = s.scalars(select(ApiKey).order_by(ApiKey.created_at)).all()
            return {"keys": [{"id": k.id, "name": k.name, "created_at": k.created_at, "last_used": k.last_used}
                             for k in rows]}

    @app.get("/api/v1/keys", dependencies=signed_in)
    def get_keys() -> dict:
        return listing()

    @app.post("/api/v1/keys", dependencies=signed_in)
    def make_key(body: KeyIn, request: Request) -> dict:
        key = secrets.token_urlsafe(32)
        with sessions.begin() as s:
            if len(s.scalars(select(ApiKey.id)).all()) >= MAX_KEYS:
                raise HTTPException(400, "That's a lot of keys. Remove one you don't use first.")
            s.add(ApiKey(id=secrets.token_hex(6), name=body.name.strip() or "Home Assistant", key_hash=_hash(key)))
        host = request.url.hostname
        where = f"https://{host}:{secure['port']}" if secure["port"] else str(request.base_url).rstrip("/")
        code = {"url": where, "key": key}
        if secure["port"] and secure.get("fingerprint"):
            code["cert"] = secure["fingerprint"]
        packed = base64.urlsafe_b64encode(json.dumps(code).encode()).decode().rstrip("=")
        return {**listing(), "code": f"scavenger-{packed}", "address": where}

    @app.delete("/api/v1/keys/{key_id}", dependencies=signed_in)
    def drop_key(key_id: str) -> dict:
        with sessions.begin() as s:
            if row := s.get(ApiKey, key_id):
                s.delete(row)
        return listing()

    @app.get("/api/v1/alerts")
    def alerts(request: Request, authorization: Annotated[str, Header(max_length=300)] = "") -> dict:
        who = client(request)
        if not limiter.attempt(who):
            raise HTTPException(429, "Too many attempts. Wait a minute and try again.")
        scheme, _, key = authorization.partition(" ")
        with sessions.begin() as s:
            row = s.scalars(select(ApiKey).where(ApiKey.key_hash == _hash(key))).first() if scheme == "Bearer" else None
            if row is None:
                raise HTTPException(401, "That key isn't valid.")
            limiter.reset(who)
            if row.last_used is None or now() - row.last_used > timedelta(minutes=4):
                row.last_used = now()
            return news(s, {"last_finished": scanner.status.last_finished})
