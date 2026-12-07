"""Docker connections: one per machine."""

from __future__ import annotations

from fastapi import FastAPI, HTTPException
from pydantic import BaseModel, Field

from .discovery.scan import Scanner
from .integrations import docker
from .model import apps
from .model.graph import build_graph
from .model.identity import _canonical
from .model.store import Entity, Integration, now


class DockerIn(BaseModel):
    entity_id: str = Field(max_length=36)
    port: int = Field(default=docker.PORT, ge=1, le=65535)


def add_routes(app: FastAPI, scanner: Scanner, signed_in: list, transport=None) -> None:  # noqa: ANN001
    sessions = scanner.engine.sessions

    def status() -> dict:
        with sessions.begin() as s:
            graph = build_graph(s)
            names = {n["id"]: n["name"] for n in graph["nodes"]}
            hosts = [{"id": v["id"], "device": {"id": e, "name": names[e]}, "apps": len(v["apps"]),
                      "version": v["version"], "error": v["error"], "checked_at": v["checked_at"]}
                     for e, v in apps.view(s, graph).items()]
            known = {h["id"] for h in hosts}
            hosts += [{"id": i, "device": None, "apps": 0, "version": None, "error": "This device is gone.",
                       "checked_at": r.checked_at} for r in docker.rows(s)
                      if (i := r.kind.split(":", 1)[1]) not in known]
            return {"hosts": sorted(hosts, key=lambda h: (h["device"] or {}).get("name", ""))}

    def where(s, entity_id: str) -> str:  # noqa: ANN001
        ent = s.get(Entity, entity_id)
        if ent is None or ent.merged_into:
            raise HTTPException(404, "No such device.")
        ip = docker.address(s, entity_id)
        if ip is None:
            raise HTTPException(400, "Scavenger doesn't know this machine's address.")
        return ip

    @app.get("/api/v1/integrations/docker", dependencies=signed_in)
    def get_docker() -> dict:
        return status()

    @app.get("/api/v1/integrations/docker/setup/{entity_id}", dependencies=signed_in)
    def setup(entity_id: str) -> dict:
        with sessions() as s:
            ip = where(s, entity_id)
        me = docker.own_address(ip)
        if me is None:
            raise HTTPException(400, "Scavenger has no route to that machine.")
        return {"command": docker.command(me), "address": ip, "scavenger": me}

    @app.post("/api/v1/integrations/docker", dependencies=signed_in)
    def connect(body: DockerIn) -> dict:
        with sessions() as s:
            ip = where(s, body.entity_id)
        try:
            found = docker.fetch(ip, body.port, transport)
        except docker.DockerError as e:
            raise HTTPException(400, str(e)) from e
        with sessions.begin() as s:
            row = next((r for r in docker.rows(s) if _canonical(s, r.state["entity"]) == body.entity_id), None)
            row = row or Integration(kind=docker.new_kind(), url="", secret="")  # nothing secret: no password involved
            row.state = {"entity": body.entity_id, "port": body.port, "me": docker.own_address(ip), **found}
            row.checked_at, row.error = now(), None
            s.add(row)
        return status()

    @app.post("/api/v1/integrations/docker/check", dependencies=signed_in)
    def check() -> dict:
        docker.sync(scanner.engine, transport)
        return status()

    @app.delete("/api/v1/integrations/docker/{host_id}", dependencies=signed_in)
    def disconnect(host_id: str) -> dict:
        with sessions.begin() as s:
            if row := s.get(Integration, f"docker:{host_id}"):
                s.delete(row)
        return status()
