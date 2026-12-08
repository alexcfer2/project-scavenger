"""Turn Proxmox's inventory into observations: the host(s), and which VMs and containers run on them.

A guest is matched to the device the network scan already found by its MAC address, so a container seen on
the network and listed by Proxmox becomes one thing: "immich-lxc, LXC 105 on proxmox".
"""

from __future__ import annotations

import hashlib
import logging
from datetime import UTC, datetime

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..model.engine import Engine
from ..model.identity import Strength, _canonical, _has_active, merge
from ..model.observations import Identifier, IdType, Kind, Observation, Scope
from ..model.store import IdentifierRow, Integration, now
from ..vault import Vault
from . import proxmox

log = logging.getLogger("scavenger.proxmox")


def rows(s: Session) -> list[Integration]:
    """Every connected Proxmox. The first is simply "proxmox"; others are "proxmox:<id>". What one calls VM 100 is
    nothing to do with another's VM 100, so a connection's kind is also where its names and numbers belong."""
    ours = (Integration.kind == "proxmox") | Integration.kind.like("proxmox:%")
    return list(s.scalars(select(Integration).where(ours).order_by(Integration.kind)))


def new_kind(url: str, another: bool) -> str:
    """From the address, so connecting the same one again later picks up where it left off."""
    return f"proxmox:{hashlib.sha256(url.encode()).hexdigest()[:12]}" if another else "proxmox"


def node_of(s: Session, entity_id: str) -> tuple[Integration, str] | None:
    """The connection and the node's name there, if this device is a Proxmox server seen from the inside."""
    for r in s.scalars(select(IdentifierRow).where(IdentifierRow.entity_id == entity_id, IdentifierRow.active.is_(True),
                                                   IdentifierRow.type == "integration_id")):
        row = s.get(Integration, r.scope)
        if row and r.value.startswith("pve-node/") and r.scope.split(":")[0] == "proxmox":
            return row, r.value.split("/", 1)[1]
    return None


def _address_scope(engine: Engine, ip: str) -> str | None:
    """The scope under which the network scan knows this address, so both sources agree on it."""
    with engine.sessions() as s:
        row = s.scalars(select(IdentifierRow).where(IdentifierRow.type == "ipv4", IdentifierRow.value == ip,
                                                    IdentifierRow.active.is_(True))).first()
        return row.scope if row else None


def node_subject(engine: Engine, kind: str, node: str, networks: list[dict]) -> list[Identifier]:
    subject = [Identifier(type=IdType.INTEGRATION_ID, value=f"pve-node/{node}", scope=kind)]
    for iface in networks:
        ip = str(iface.get("address") or "")
        if ip and (scope := _address_scope(engine, ip)):
            subject.append(Identifier(type=IdType.IPV4, value=ip, scope=scope))
    return subject


def sync(engine: Engine, vault: Vault, run: str, transport=None) -> None:  # noqa: ANN001
    with engine.sessions() as s:
        kinds = [r.kind for r in rows(s)]
    for kind in kinds:
        try:
            _sync_one(engine, vault, run, kind, transport)
        except Exception as e:  # noqa: BLE001  one server's trouble must not hide the others
            log.warning("proxmox sync failed: %s", type(e).__name__, exc_info=True)


def _sync_one(engine: Engine, vault: Vault, run: str, kind: str, transport=None) -> None:  # noqa: ANN001
    scope = Scope(kind="integration", id=kind)
    with engine.sessions() as s:
        row = s.get(Integration, kind)
        if row is None:
            return
        url, secret, pem = row.url, row.secret, row.cert_pem
    t = datetime.now(UTC)
    try:
        cred = vault.decrypt(secret, kind)
        client = proxmox.Client(url, cred["token_id"], cred["secret"], cert_pem=pem, transport=transport)
        try:
            inv = client.inventory()
        finally:
            client.close()
    except (proxmox.ProxmoxError, ValueError, KeyError) as e:
        log.warning("proxmox sync failed: %s", e)
        with engine.sessions.begin() as s:
            if row := s.get(Integration, kind):
                row.error = str(e)
        return

    base = dict(collector="proxmox", collector_version="0.1.0", run=run, observed_at=t, scope=scope)
    obs = []
    for n in inv["nodes"]:
        name = str(n.get("node", ""))
        obs.append(Observation(**base, subject=node_subject(engine, kind, name, inv["node_networks"].get(name, [])),
                               kind=Kind.HOST_SEEN, data={"name": name}))
        obs.append(Observation(**base, subject=node_subject(engine, kind, name, [])[:1], kind=Kind.NAME,
                               data={"name": name, "source": "proxmox"}))
    guests = []
    for g in inv["guests"]:
        vmid, node = str(g.get("vmid")), str(g.get("node"))
        macs = [n["mac"] for n in g.get("nics", []) if n.get("mac")]
        subject = [Identifier(type=IdType.PROXMOX_VMID, value=vmid, scope=kind)]
        subject += [Identifier(type=IdType.MAC, value=m) for m in macs[:8]]
        what = "LXC" if g.get("type") == "lxc" else "VM"
        info = {"name": g.get("name") or g.get("hostname") or f"{what} {vmid}", "status": g.get("status"),
                "kind": what, "vmid": int(vmid) if vmid.isdigit() else vmid, "node": node,
                "host": [{"type": "integration_id", "value": f"pve-node/{node}", "scope": kind}]}
        obs.append(Observation(**base, subject=subject, kind=Kind.GUEST if what == "VM" else Kind.CONTAINER,
                               data=info))
        guests.append({k: v for k, v in info.items() if k != "host"} | {"macs": macs})
    results = engine.ingest(obs)
    _merge_node_addresses(engine, kind, inv)
    ambiguous = sum(1 for r in results if r.ambiguous)
    engine.record_coverage(run, scope.id, "proxmox", "ok", ["guest_placement"], t)
    with engine.sessions.begin() as s:
        row = s.get(Integration, kind)
        if row is None:
            return  # disconnected meanwhile
        row.state = {"cluster": inv.get("cluster"), "nodes": [str(n.get("node")) for n in inv["nodes"]],
                     "guests": guests,
                     "node_nics": {k: proxmox.physical_nics(v) for k, v in inv["node_networks"].items()},
                     "node_info": inv.get("node_info", {}),
                     "synced_at": t.isoformat()}
        row.checked_at, row.error = now(), None
    log.info("proxmox sync: %d nodes, %d guests (%d ambiguous)", len(inv["nodes"]), len(guests), ambiguous)


def _merge_node_addresses(engine: Engine, kind: str, inv: dict) -> None:
    """Proxmox states each node's own addresses. Whatever the network scan found at those addresses (now or
    before, e.g. if an earlier sync couldn't read the node's network yet) is that node: merge it in."""
    with engine.sessions.begin() as s:
        for n in inv["nodes"]:
            name = str(n.get("node", ""))
            node_row = s.scalars(select(IdentifierRow).where(IdentifierRow.type == "integration_id",
                                                             IdentifierRow.value == f"pve-node/{name}",
                                                             IdentifierRow.scope == kind,
                                                             IdentifierRow.active.is_(True))).first()
            if node_row is None:
                continue
            node = _canonical(s, node_row.entity_id)
            for iface in inv["node_networks"].get(name, []):
                ip = str(iface.get("address") or "")
                if not ip:
                    continue
                holders = {_canonical(s, r.entity_id) for r in s.scalars(select(IdentifierRow).where(
                    IdentifierRow.type == "ipv4", IdentifierRow.value == ip)).all()}
                for other in sorted(holders - {node}):
                    if not _has_active(s, other, Strength.AUTHORITATIVE):
                        merge(s, node, other, "rule:hypervisor-address", f"Proxmox reports {ip} as node {name}'s")
                        for r in s.scalars(select(IdentifierRow).where(IdentifierRow.entity_id == node,
                                                                       IdentifierRow.type == "ipv4",
                                                                       IdentifierRow.value == ip)).all():
                            r.active = True  # the address is the node's again
