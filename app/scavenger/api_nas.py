"""NAS connections: one per NAS."""

from __future__ import annotations

from fastapi import FastAPI, HTTPException
from pydantic import BaseModel, Field

from .discovery.scan import Scanner
from .integrations import nas
from .integrations.docker import address
from .model import storage
from .model.graph import build_graph
from .model.identity import _canonical
from .model.store import Entity, Integration, now
from .vault import Vault


class NasIn(BaseModel):
    entity_id: str = Field(max_length=36)
    user: str = Field(min_length=1, max_length=32)
    auth: str = Field(min_length=8, max_length=128)
    privacy: str = Field(min_length=8, max_length=128)


def add_routes(app: FastAPI, scanner: Scanner, signed_in: list, vault: Vault | None,
               reader: nas.Reader = nas.read) -> None:
    sessions = scanner.engine.sessions

    def status() -> dict:
        with sessions.begin() as s:
            graph = build_graph(s)
            names = {n["id"]: n["name"] for n in graph["nodes"]}
            found = [{"id": v["id"], "device": {"id": e, "name": names[e]}, "model": v.get("model"),
                      "error": v["error"], "checked_at": v["checked_at"]}
                     for e, v in storage.view(s, graph).items()]
            known = {h["id"] for h in found}
            found += [{"id": i, "device": None, "model": None, "error": "This device is gone.",
                       "checked_at": r.checked_at} for r in nas.rows(s)
                      if (i := r.kind.split(":", 1)[1]) not in known]
            return {"hosts": found}

    @app.get("/api/v1/integrations/nas", dependencies=signed_in)
    def get_nas() -> dict:
        return status()

    @app.post("/api/v1/integrations/nas", dependencies=signed_in)
    def connect(body: NasIn) -> dict:
        if vault is None:
            raise HTTPException(503, "Credential storage isn't available.")
        with sessions() as s:
            ent = s.get(Entity, body.entity_id)
            if ent is None or ent.merged_into:
                raise HTTPException(404, "No such device.")
            ip = address(s, body.entity_id)
        if ip is None:
            raise HTTPException(400, "Scavenger doesn't know its address.")
        cred = {"user": body.user.strip(), "auth": body.auth, "privacy": body.privacy}
        try:
            found = nas.report(nas.call(reader, ip, cred))
        except nas.NasError as e:
            raise HTTPException(400, str(e)) from e
        with sessions.begin() as s:
            row = next((r for r in nas.rows(s) if _canonical(s, r.state["entity"]) == body.entity_id), None)
            row = row or Integration(kind=nas.new_kind(), url="")
            row.secret = vault.encrypt(cred, row.kind)
            row.state = {"entity": body.entity_id, "report": found}
            row.checked_at, row.error = now(), None
            s.add(row)
        return status()

    @app.post("/api/v1/integrations/nas/check", dependencies=signed_in)
    def check() -> dict:
        if vault is not None:
            nas.sync(scanner.engine, vault, reader)
        return status()

    @app.delete("/api/v1/integrations/nas/{nas_id}", dependencies=signed_in)
    def disconnect(nas_id: str) -> dict:
        with sessions.begin() as s:
            if row := s.get(Integration, f"nas:{nas_id}"):
                s.delete(row)
        return status()
