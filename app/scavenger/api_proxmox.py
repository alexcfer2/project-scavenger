"""Proxmox connections: one per server, or per cluster."""

from __future__ import annotations

from fastapi import FastAPI, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import select

from .discovery.scan import Scanner
from .integrations import hypervisor_sync, opnsense, proxmox
from .model.graph import build_graph
from .model.store import IdentifierRow, Integration, now
from .vault import Vault


class ProxmoxIn(BaseModel):
    url: str = Field(min_length=1, max_length=200)
    token_id: str = Field(min_length=3, max_length=200)
    secret: str = Field(min_length=1, max_length=256)


def add_routes(app: FastAPI, scanner: Scanner, signed_in: list, vault: Vault | None, transport=None) -> None:  # noqa: ANN001
    sessions = scanner.engine.sessions

    def row_for(s, host_id: str) -> Integration | None:  # noqa: ANN001
        return s.get(Integration, "proxmox" if host_id == "main" else f"proxmox:{host_id}")

    def status() -> dict:
        with sessions.begin() as s:
            hosts = []
            for r in hypervisor_sync.rows(s):
                state = r.state or {}
                guests = state.get("guests", [])
                hosts.append({"id": r.kind.partition(":")[2] or "main", "url": r.url, "nodes": state.get("nodes", []),
                              "guests": len(guests), "running": sum(g.get("status") == "running" for g in guests),
                              "fingerprint": opnsense.fingerprint(r.cert_pem) if r.cert_pem else None,
                              "checked_at": r.checked_at, "error": r.error})
            used = {h["url"] for h in hosts}
            suggested = []
            for n in build_graph(s)["nodes"]:
                if n["category"] != "hypervisor" or hypervisor_sync.node_of(s, n["id"]):
                    continue  # already seen from the inside
                ip = s.scalars(select(IdentifierRow).where(IdentifierRow.entity_id == n["id"],
                                                           IdentifierRow.type == "ipv4",
                                                           IdentifierRow.active.is_(True))).first()
                if ip and (url := f"https://{ip.value}:8006") not in used:
                    suggested.append({"name": n["name"], "url": url})
            return {"connected": bool(hosts), "hosts": hosts, "suggested": suggested}

    @app.get("/api/v1/integrations/proxmox", dependencies=signed_in)
    def get_proxmox() -> dict:
        return status()

    @app.post("/api/v1/integrations/proxmox", dependencies=signed_in)
    def connect(body: ProxmoxIn) -> dict:
        if vault is None:
            raise HTTPException(503, "Credential storage isn't available.")
        try:
            client = proxmox.Client(body.url, body.token_id, body.secret, transport=transport)
            try:
                found = client.check()
            finally:
                client.close()
        except proxmox.ProxmoxError as e:
            raise HTTPException(400, str(e)) from e
        if not found["nodes"]:
            raise HTTPException(400, "The token works but can't see anything yet. Give the user and the token "
                                     "the PVEAuditor role on / (Datacenter → Permissions).")
        with sessions.begin() as s:
            all_ = hypervisor_sync.rows(s)
            row = next((r for r in all_ if r.url == client.url), None)
            for r in all_:
                mine = r.state or {}
                if r is not row and found["cluster"] and mine.get("cluster") == found["cluster"] \
                        and set(mine.get("nodes", [])) & set(found["names"]):
                    raise HTTPException(400, f"That server is in the cluster {found['cluster']}, which is already "
                                             f"connected through {r.url}. Its VMs and containers are on your map.")
            row = row or Integration(kind=hypervisor_sync.new_kind(client.url, bool(all_)), state={})
            row.url, row.cert_pem, row.capabilities = client.url, client.cert_pem, found
            row.secret = vault.encrypt({"token_id": body.token_id.strip(), "secret": body.secret.strip()}, row.kind)
            row.state = {**(row.state or {}), "cluster": found["cluster"], "nodes": found["names"]}
            row.checked_at, row.error = now(), None
            s.add(row)
        scanner.trigger()  # show the VMs and containers straight away
        return status()

    @app.post("/api/v1/integrations/proxmox/{host_id}/check", dependencies=signed_in)
    def check(host_id: str) -> dict:
        """Check again with the stored token (after fixing permissions in Proxmox)."""
        with sessions.begin() as s:
            row = row_for(s, host_id)
            if row is None or vault is None:
                raise HTTPException(404, "That Proxmox isn't connected.")
            try:
                cred = vault.decrypt(row.secret, row.kind)
                client = proxmox.Client(row.url, cred["token_id"], cred["secret"], cert_pem=row.cert_pem,
                                        transport=transport)
                try:
                    row.capabilities = client.check()
                finally:
                    client.close()
                row.error = None
            except proxmox.ProxmoxError as e:
                row.error = str(e)
            except (ValueError, KeyError):
                row.error = "The saved token can't be read. Connect it again."
            row.checked_at = now()
        scanner.trigger()
        return status()

    @app.delete("/api/v1/integrations/proxmox/{host_id}", dependencies=signed_in)
    def disconnect(host_id: str) -> dict:
        with sessions.begin() as s:
            if row := row_for(s, host_id):
                s.delete(row)
        return status()
