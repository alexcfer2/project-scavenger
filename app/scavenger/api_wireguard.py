"""WireGuard connections: one per server."""

from __future__ import annotations

from fastapi import FastAPI, HTTPException
from pydantic import BaseModel, Field

from .discovery.scan import Scanner
from .integrations import wireguard
from .integrations.docker import address
from .model import vpn
from .model.graph import build_graph
from .model.identity import _canonical
from .model.store import Entity, Integration, now
from .vault import Vault


class WireguardIn(BaseModel):
    entity_id: str = Field(max_length=36)
    source: str = Field(pattern=r"^(wgeasy|exporter)$")
    password: str = Field(default="", max_length=256)


class PeerIn(BaseModel):
    name: str = Field(default="", max_length=60)
    home: str | None = Field(default=None, max_length=36)


def add_routes(app: FastAPI, scanner: Scanner, signed_in: list, vault: Vault | None, transport=None) -> None:  # noqa: ANN001
    sessions = scanner.engine.sessions

    def status() -> dict:
        with sessions.begin() as s:
            return {"hosts": [{**{k: v[k] for k in ("id", "machine", "error", "checked_at")}, "peers": len(v["peers"])}
                              for v in vpn.view(s, build_graph(s))]}

    def where(s, entity_id: str) -> str:  # noqa: ANN001
        ent = s.get(Entity, entity_id)
        if ent is None or ent.merged_into:
            raise HTTPException(404, "No such device.")
        ip = address(s, entity_id)
        if ip is None:
            raise HTTPException(400, "Scavenger doesn't know this machine's address.")
        return ip

    @app.get("/api/v1/integrations/wireguard", dependencies=signed_in)
    def get_wireguard() -> dict:
        return status()

    @app.get("/api/v1/integrations/wireguard/setup/{entity_id}", dependencies=signed_in)
    def setup(entity_id: str) -> dict:
        with sessions() as s:
            return {"command": wireguard.command(where(s, entity_id))}

    @app.post("/api/v1/integrations/wireguard", dependencies=signed_in)
    def connect(body: WireguardIn) -> dict:
        if vault is None:
            raise HTTPException(503, "Credential storage isn't available.")
        with sessions() as s:
            ip = where(s, body.entity_id)
        try:
            peers = wireguard.fetch(ip, body.source, body.password, transport)
        except wireguard.WireguardError as e:
            raise HTTPException(400, str(e)) from e
        with sessions.begin() as s:
            row = next((r for r in wireguard.rows(s) if _canonical(s, r.state["entity"]) == body.entity_id), None)
            row = row or Integration(kind=wireguard.new_kind(), url="", state={})
            row.secret = vault.encrypt({"password": body.password}, row.kind)
            row.state = {"said": (row.state or {}).get("said", {}), "entity": body.entity_id, "source": body.source,
                         "peers": peers}
            row.checked_at, row.error = now(), None
            s.add(row)
        return status()

    @app.post("/api/v1/integrations/wireguard/check", dependencies=signed_in)
    def check() -> dict:
        if vault is not None:
            wireguard.sync(scanner.engine, vault, transport)
        return status()

    @app.post("/api/v1/integrations/wireguard/{host_id}/peers/{peer_id}", dependencies=signed_in)
    def say(host_id: str, peer_id: str, body: PeerIn) -> dict:
        """What you call a device, and which one at home it is."""
        with sessions.begin() as s:
            row = s.get(Integration, f"wg:{host_id}")
            if row is None or peer_id not in {p["id"] for p in row.state.get("peers", [])}:
                raise HTTPException(404, "No such device.")
            if body.home:
                ent = s.get(Entity, body.home)
                if ent is None or ent.merged_into:
                    raise HTTPException(404, "No such device.")
            said = {"name": body.name.strip(), "home": body.home}
            row.state = {**row.state, "said": {**row.state.get("said", {}), peer_id: said}}
        return status()

    @app.delete("/api/v1/integrations/wireguard/{host_id}", dependencies=signed_in)
    def disconnect(host_id: str) -> dict:
        with sessions.begin() as s:
            if row := s.get(Integration, f"wg:{host_id}"):
                s.delete(row)
        return status()
