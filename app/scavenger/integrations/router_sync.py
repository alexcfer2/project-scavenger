"""Turn what OPNsense reports into observations: networks (VLANs), devices on them, and the internet link.

Runs at the end of each scan when a router is connected. Read-only; uses the stored, encrypted key.
"""

from __future__ import annotations

import ipaddress
import logging
from dataclasses import dataclass, field
from datetime import UTC, datetime

from ..model.engine import Engine
from ..model.observations import Identifier, IdType, Kind, Observation, Scope
from ..model.store import Integration, now
from ..vault import Vault
from . import opnsense

log = logging.getLogger("scavenger.router")
CGNAT = ipaddress.ip_network("100.64.0.0/10")


@dataclass
class RouterNetwork:
    scope: str
    name: str
    subnet: str
    interface: str
    vlan: int | None = None
    speed_mbit: int | None = None
    link: str | None = None


def link_speed(media: str | None) -> int | None:
    """'2500Base-T <full-duplex>' -> 2500, '100baseTX' -> 100, '10Gbase-SR' -> 10000."""
    import re
    m = re.match(r"\s*(\d+)\s*(g)?base", str(media or ""), re.IGNORECASE)
    if not m:
        return None
    return int(m.group(1)) * (1000 if m.group(2) else 1)


@dataclass
class SyncResult:
    networks: list[RouterNetwork] = field(default_factory=list)
    targets: dict[str, list[str]] = field(default_factory=dict)  # scope -> IPs worth a port check
    wan: dict = field(default_factory=dict)
    error: str | None = None


def _rows(data) -> list[dict]:  # noqa: ANN001
    if isinstance(data, dict):
        data = data.get("rows", data.get("items", []))
    return [r for r in data if isinstance(r, dict)] if isinstance(data, list) else []


def _wan_info(interfaces: list[dict], gateways: list[dict]) -> dict:
    wan = next((i for i in interfaces if i.get("identifier") == "wan"), None)
    info: dict = {}
    if wan:
        info["interface"] = wan.get("device")
        info["speed_mbit"] = link_speed(wan.get("media"))
        addr = str(wan.get("addr4") or "").split("/")[0]
        info["address"] = addr or None
        info["link"] = wan.get("status")
        try:
            ip = ipaddress.ip_address(addr)
            info["cgnat"] = ip in CGNAT
            info["private"] = ip.is_private and ip not in CGNAT
        except ValueError:
            pass
    gw = next((g for g in gateways if g.get("name", "").upper().startswith("WAN")), gateways[0] if gateways else None)
    if gw:
        info["gateway"] = gw.get("address")
        info["online"] = str(gw.get("status_translated", "")).lower() == "online"
        delay = str(gw.get("delay", "")).replace("ms", "").strip()
        info["latency_ms"] = round(float(delay), 1) if delay.replace(".", "", 1).isdigit() else None
    return info


def sync(engine: Engine, vault: Vault, run: str, local_scopes: dict[str, str], transport=None) -> SyncResult:  # noqa: ANN001
    """`local_scopes` maps subnets Scavenger sweeps itself to their scope ids, so the same network gets one id."""
    result = SyncResult()
    with engine.sessions() as s:
        row = s.get(Integration, "opnsense")
        if row is None:
            return result
        url, secret, pem, caps = row.url, row.secret, row.cert_pem, row.capabilities or {}
    path = {k: (v or {}).get("path") for k, v in caps.items() if (v or {}).get("status") == "ok"}
    t = datetime.now(UTC)
    try:
        cred = vault.decrypt(secret, "opnsense")
        client = opnsense.Client(url, cred["key"], cred["secret"], cert_pem=pem, transport=transport)
        try:
            data = {k: client.get(p)[1] for k, p in path.items() if p}
            hardware = _router_hardware(client, data.get("system")) if "system" in path else None
        finally:
            client.close()
    except (opnsense.OPNsenseError, ValueError, KeyError) as e:
        result.error = str(e)
        log.warning("router sync failed: %s", e)
        with engine.sessions.begin() as s:
            s.get(Integration, "opnsense").error = result.error
        return result

    interfaces = _rows(data.get("interfaces"))
    own_ips = {str(i.get("addr4") or "").split("/")[0] for i in interfaces}  # the router's own addresses
    by_device: dict[str, RouterNetwork] = {}
    for i in interfaces:
        ident, addr = i.get("identifier"), i.get("addr4")
        if not ident or ident == "wan" or not addr or i.get("device", "").startswith("lo"):
            continue
        try:
            net = ipaddress.ip_interface(addr).network
        except ValueError:
            continue
        if not net.is_private:
            continue
        scope = local_scopes.get(str(net)) or f"router:{i.get('device')}:{net}"
        vlan = i.get("vlan_tag")
        tag = int(vlan) if str(vlan or "").isdigit() else None
        by_device[i.get("device")] = RouterNetwork(scope, str(i.get("description") or ident), str(net),
                                                   str(i.get("device")), tag, link_speed(i.get("media")),
                                                   i.get("status"))
    result.networks = list(by_device.values())
    result.wan = _wan_info(interfaces, _rows(data.get("gateways")))

    names = {}  # MAC -> DHCP hostname
    for lease in _rows(data.get("leases")):
        mac, host = str(lease.get("hwaddr", "")).upper(), str(lease.get("hostname", "")).strip()
        if mac and host and host != "*":
            names[mac] = host

    obs: list[Observation] = []
    for entry in _rows(data.get("arp")) if "arp" in data else []:
        netw = by_device.get(entry.get("intf"))
        mac, ip = str(entry.get("mac", "")), str(entry.get("ip", ""))
        if netw is None or entry.get("expired") or not mac or "incomplete" in mac or ip in own_ips:
            continue  # the router's own address on each network is the router itself, not another device
        try:
            if ipaddress.ip_address(ip) not in ipaddress.ip_network(netw.subnet):
                continue
            subject = [Identifier(type=IdType.MAC, value=mac), Identifier(type=IdType.IPV4, value=ip, scope=netw.scope)]
        except ValueError:
            continue
        host = names.get(subject[0].value) or str(entry.get("hostname") or "").strip(".")
        if host and host != "?":
            subject.append(Identifier(type=IdType.HOSTNAME, value=host, scope=netw.scope))
        scope = Scope(kind="segment", id=netw.scope)
        base = dict(collector="opnsense", collector_version="0.1.0", run=run, observed_at=t, scope=scope)
        obs.append(Observation(**base, subject=subject, kind=Kind.HOST_SEEN))
        vendor = str(entry.get("manufacturer") or "").strip()
        if vendor:
            obs.append(Observation(**base, subject=subject[:2], kind=Kind.INTERFACE, data={"mac": subject[0].value,
                                                                                            "vendor": vendor}))
        if host and host != "?":
            obs.append(Observation(**base, subject=subject[1:2], kind=Kind.NAME, data={"name": host, "source": "dhcp"}))
        if netw.scope not in local_scopes.values():
            result.targets.setdefault(netw.scope, []).append(ip)

    engine.ingest(obs)
    _fold_router_addresses(engine, own_ips - {""})
    for netw in result.networks:
        if "arp" in path:
            engine.record_coverage(run, netw.scope, "opnsense-arp", "ok", ["presence", "mac"], t)
    with engine.sessions.begin() as s:
        row = s.get(Integration, "opnsense")
        best = dict((row.state or {}).get("best_mbit") or {})  # the fastest each port has run, to notice a drop
        for n in result.networks:
            if n.speed_mbit and n.link == "up":
                best[n.interface] = max(best.get(n.interface, 0), n.speed_mbit)
        row.state = {"best_mbit": best, "networks": [n.__dict__ for n in result.networks], "wan": result.wan,
                     "system": hardware,
                     "tailscale": any(str(i.get("device", "")).startswith("tailscale") for i in interfaces),
                     "synced_at": t.isoformat()}
        row.checked_at, row.error = now(), None
    log.info("router sync: %d networks, %d observations", len(result.networks), len(obs))
    return result


def _router_hardware(client: opnsense.Client, info) -> dict | None:  # noqa: ANN001
    """CPU, memory, version and uptime: the dashboard's own read-only calls (privilege "Lobby: Dashboard")."""
    out: dict = {"product": "OPNsense"}
    if isinstance(info, dict):
        versions = [str(v) for v in info.get("versions", []) if isinstance(v, str)]
        first = versions[0] if versions else ""
        out["version"] = first.removeprefix("OPNsense ").split("-")[0] or None
    for path, key in (("/api/diagnostics/cpu_usage/get_c_p_u_type", "cpu"),
                      ("/api/diagnostics/system/system_resources", "memory"),
                      ("/api/diagnostics/system/system_time", "uptime")):
        try:
            status, d = client.get(path)
        except opnsense.OPNsenseError:
            continue
        if status != 200:
            continue
        if key == "cpu" and isinstance(d, list) and d:
            out["cpu"] = str(d[0])[:120]
        elif key == "memory" and isinstance(d, dict):
            total = str((d.get("memory") or {}).get("total", ""))
            out["memory_gb"] = round(int(total) / 2**30, 1) if total.isdigit() else None
        elif key == "uptime" and isinstance(d, dict):
            out["uptime"] = str(d.get("uptime", ""))[:40] or None
    return out if len(out) > 1 else None


def _fold_router_addresses(engine: Engine, own_ips: set[str]) -> None:
    """The router has an address on every network. Anything previously recorded at one of those addresses is
    the router itself: merge it into the gateway device."""
    from sqlalchemy import select

    from ..model.identity import Strength, _canonical, _has_active, merge
    from ..model.store import Fact, IdentifierRow
    with engine.sessions.begin() as s:
        gateways = {_canonical(s, f.entity_id) for f in s.scalars(select(Fact).where(
            Fact.kind == "route", Fact.open.is_(True))).all() if f.value.get("role") == "gateway"}
        if len(gateways) != 1:
            return
        gateway = next(iter(gateways))
        holders = {_canonical(s, r.entity_id) for r in s.scalars(select(IdentifierRow).where(
            IdentifierRow.type == "ipv4", IdentifierRow.value.in_(sorted(own_ips)))).all()}
        for other in sorted(holders - {gateway}):
            if not _has_active(s, other, Strength.AUTHORITATIVE):
                merge(s, gateway, other, "rule:router-address", "the router's own address on one of its networks")
