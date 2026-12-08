"""Network health: ping tracking, speed tests."""

from __future__ import annotations

import asyncio
import os
import time

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field
from sqlalchemy import select

from .discovery.scan import Scanner
from .integrations.docker import address
from .model import health
from .model.engine import live_entities
from .model.graph import build_graph
from .model.store import Entity, SpeedTest, now
from .monitor import Monitor, MonitorError

BLOCK = os.urandom(1024 * 1024)
DOWN_BLOCKS, UP_LIMIT = 100, 32 * 1024 * 1024
Mbit = Field(ge=0, le=200000, allow_inf_nan=False)


class HealthPatch(BaseModel):
    ping: bool | None = None
    daily: bool | None = None
    offset: int | None = Field(default=None, ge=-840, le=840)  # your clock, in minutes ahead of UTC


class WhoIn(BaseModel):
    entity_id: str | None = Field(default=None, max_length=36)


class SpeedIn(WhoIn):
    down: float = Mbit
    up: float = Mbit
    ping: float = Field(ge=0, le=60000, allow_inf_nan=False)


def add_routes(app: FastAPI, scanner: Scanner, signed_in: list, monitor: Monitor) -> None:
    sessions = scanner.engine.sessions
    running = {"until": 0.0}

    def whose(request: Request) -> str | None:
        ip = request.client.host if request.client else ""
        with sessions() as s:
            return next((e.id for e in live_entities(s) if address(s, e.id) == ip), None)

    def known(s, entity_id: str | None) -> str | None:  # noqa: ANN001
        ent = s.get(Entity, entity_id) if entity_id else None
        return ent.id if ent and not ent.merged_into else None

    def status() -> dict:
        with sessions.begin() as s:
            graph = build_graph(s)
            # The router itself doesn't have a browser: its address means the device behind it isn't known.
            names = {n["id"]: n["name"] for n in graph["nodes"] if not n["gateway"]}
            routers = {n["id"] for n in graph["nodes"] if n["gateway"]}
            tests = s.scalars(select(SpeedTest).order_by(SpeedTest.at.desc()).limit(400)).all()

            def tidy(t: SpeedTest) -> dict:
                return {"id": t.id, "at": t.at, "down": t.down, "up": t.up, "ping": t.ping,
                        "device": {"id": t.entity_id, "name": names[t.entity_id]} if t.entity_id in names else None,
                        "via_router": t.entity_id in routers}
            return {**monitor.settings(), "error": monitor.error, "testing": monitor.testing,
                    "devices": health.view(s, graph),
                    "internet": [tidy(t) for t in tests if t.kind == "internet"][:90],
                    "tests": [tidy(t) for t in tests if t.kind == "device"][:20]}

    @app.get("/api/v1/health", dependencies=signed_in)
    def get_health() -> dict:
        return status()

    @app.patch("/api/v1/health", dependencies=signed_in)
    def patch_health(body: HealthPatch) -> dict:
        monitor.set(**{k: v for k, v in body.model_dump().items() if v is not None})
        return status()

    @app.get("/api/v1/health/{entity_id}", dependencies=signed_in)
    def device_health(entity_id: str, hours: int = 24) -> dict:
        if hours not in (24, 168, 720):
            raise HTTPException(422, "Choose a day, a week or a month.")
        with sessions() as s:
            ent = s.get(Entity, entity_id)
            if ent is None or ent.merged_into:
                raise HTTPException(404, "No such device.")
            return {"points": health.history(s, entity_id, hours)}

    # ---- speed between the device you're holding and Scavenger
    @app.post("/api/v1/speed/start", dependencies=signed_in)
    def start() -> dict:
        if time.monotonic() < running["until"]:
            raise HTTPException(409, "Another test is running. Two at once would slow each other down.")
        running["until"] = time.monotonic() + 30
        return {"ok": True}

    @app.get("/api/v1/speed/ping", dependencies=signed_in)
    def quick() -> dict:
        return {}

    def allowed() -> None:
        if time.monotonic() >= running["until"]:
            raise HTTPException(409, "Start a test first.")

    @app.get("/api/v1/speed/down", dependencies=signed_in)
    async def down() -> StreamingResponse:
        allowed()

        async def body():  # noqa: ANN202
            for _ in range(DOWN_BLOCKS):
                if time.monotonic() >= running["until"]:
                    return
                yield BLOCK
        return StreamingResponse(body(), media_type="application/octet-stream")

    @app.post("/api/v1/speed/up", dependencies=signed_in)
    async def up(request: Request) -> dict:
        allowed()
        total = 0
        async for chunk in request.stream():
            total += len(chunk)
            if total > UP_LIMIT:
                raise HTTPException(413, "Too much.")
        return {"bytes": total}

    @app.post("/api/v1/speed/done", dependencies=signed_in)
    def done(body: SpeedIn, request: Request) -> dict:
        allowed()
        running["until"] = 0.0
        with sessions.begin() as s:
            found = whose(request)
            # What its user said only counts when the network can't tell.
            if found is None or any(n["id"] == found and n["gateway"] for n in build_graph(s)["nodes"]):
                found = known(s, body.entity_id) or found
            s.add(SpeedTest(kind="device", entity_id=found, at=now(), down=body.down, up=body.up, ping=body.ping))
        return status()

    @app.patch("/api/v1/speed/{test_id}", dependencies=signed_in)
    def was(test_id: int, body: WhoIn) -> dict:
        """Which device a test was on, when Scavenger couldn't tell."""
        with sessions.begin() as s:
            t = s.get(SpeedTest, test_id)
            who = known(s, body.entity_id)
            if t is None or t.kind != "device" or who is None:
                raise HTTPException(404, "No such test or device.")
            t.entity_id = who
        return status()

    @app.post("/api/v1/speed/internet", dependencies=signed_in)
    async def internet() -> dict:
        try:
            await monitor.internet()
        except MonitorError as e:
            raise HTTPException(400, str(e)) from e
        return await asyncio.to_thread(status)
