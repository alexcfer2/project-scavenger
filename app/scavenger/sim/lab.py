"""A small made-up homelab and the observations collectors would produce for it.

Never use real network data here (CLAUDE.md, CONTRIBUTING.md): addresses are 10.20.0.0/24, MACs invented.
"""

from __future__ import annotations

from dataclasses import dataclass, field, replace
from datetime import datetime

from ..model.observations import Identifier, IdType, Kind, Observation, Scope

SEGMENT = Scope(kind="segment", id="eth0:10.20.0.0/24")
PROXMOX = Scope(kind="integration", id="proxmox:lab")
CLUSTER = "lab"


@dataclass(frozen=True)
class Device:
    key: str
    mac: str
    ip: str
    hostname: str | None = None
    ports: tuple[int, ...] = ()
    mdns: tuple[str, ...] = ()
    online: bool = True
    extra_nics: tuple[tuple[str, str], ...] = ()  # (mac, ip)
    vmid: int | None = None  # set for Proxmox guests
    host: str | None = None  # Proxmox node name for guests
    node: str | None = None  # set for Proxmox nodes


@dataclass
class Lab:
    devices: dict[str, Device] = field(default_factory=dict)

    def add(self, d: Device) -> None:
        self.devices[d.key] = d

    def change(self, key: str, **kw) -> None:
        self.devices[key] = replace(self.devices[key], **kw)

    def remove(self, key: str) -> None:
        del self.devices[key]


def default_lab() -> Lab:
    lab = Lab()
    for d in [
        Device("router", "0C:11:22:00:00:01", "10.20.0.1", "router", ports=(53, 80)),
        Device("pve1", "0C:11:22:00:00:10", "10.20.0.10", "pve1", ports=(22, 8006),
               extra_nics=(("0C:11:22:00:00:11", "10.20.0.11"),), node="pve1"),
        Device("pve2", "0C:11:22:00:00:12", "10.20.0.12", "pve2", ports=(22, 8006), node="pve2"),
        Device("homeassistant", "0C:24:11:00:01:01", "10.20.0.50", "homeassistant", ports=(8123,),
               mdns=("_home-assistant._tcp",), vmid=101, host="pve1"),
        Device("nas", "0C:11:22:00:00:20", "10.20.0.20", "nas", ports=(445, 5000)),
        Device("camera", "0C:33:44:00:00:30", "10.20.0.30", None, ports=(554, 80)),
        Device("printer", "0C:55:66:00:00:40", "10.20.0.40", "printer", mdns=("_ipp._tcp",)),
        Device("phone", "DA:00:00:00:00:01", "10.20.0.100", "pixel-phone"),  # randomised MAC
        Device("pi-a", "DC:A6:32:00:00:60", "10.20.0.60", "raspberrypi", ports=(22,)),
        Device("pi-b", "DC:A6:32:00:00:61", "10.20.0.61", "raspberrypi", ports=(22,)),
        Device("plug", "0C:77:88:00:00:70", "10.20.0.70", None, ports=(1883,)),
    ]:
        lab.add(d)
    return lab


def _seg_subject(d: Device, mac: str, ip: str) -> list[Identifier]:
    ids = [Identifier(type=IdType.MAC, value=mac), Identifier(type=IdType.IPV4, value=ip, scope=SEGMENT.id)]
    if d.hostname:
        ids.append(Identifier(type=IdType.HOSTNAME, value=d.hostname, scope=SEGMENT.id))
    return ids


def network_scan(lab: Lab, run: str, at: datetime, skip: set[str] = frozenset()) -> list[Observation]:
    """What ARP + TCP + mDNS collectors report for one run. `skip` simulates a scan that died partway."""
    out: list[Observation] = []
    for d in lab.devices.values():
        if not d.online or d.key in skip:
            continue
        nics = ((d.mac, d.ip), *d.extra_nics)
        for mac, ip in nics:
            out.append(Observation(collector="arp-sweep", run=run, observed_at=at, scope=SEGMENT,
                                   subject=_seg_subject(d, mac, ip), kind=Kind.HOST_SEEN))
        ip_only = [Identifier(type=IdType.IPV4, value=d.ip, scope=SEGMENT.id)]
        if d.key == "router":  # the segment's default gateway, as read from the routing table
            out.append(Observation(collector="routes", run=run, observed_at=at, scope=SEGMENT, subject=ip_only,
                                   kind=Kind.ROUTE, data={"key": "role", "role": "gateway"}))
        for port in d.ports:
            out.append(Observation(collector="tcp-connect", run=run, observed_at=at, scope=SEGMENT,
                                   subject=ip_only, kind=Kind.PORT_OPEN, data={"proto": "tcp", "port": port}))
        for t in d.mdns:
            out.append(Observation(collector="mdns", run=run, observed_at=at, scope=SEGMENT,
                                   subject=ip_only, kind=Kind.MDNS_SERVICE,
                                   data={"type": t, "name": f"{d.hostname or d.key} {t}"}))
    return out


def proxmox_scan(lab: Lab, run: str, at: datetime) -> list[Observation]:
    """What the Proxmox integration reports: nodes (with all their NICs) and guests (with their node)."""
    out: list[Observation] = []
    for d in lab.devices.values():
        if d.node:
            subject = [Identifier(type=IdType.INTEGRATION_ID, value=f"pve-node/{d.node}", scope=CLUSTER),
                       Identifier(type=IdType.MAC, value=d.mac)]
            subject += [Identifier(type=IdType.MAC, value=m) for m, _ in d.extra_nics]
            out.append(Observation(collector="proxmox", run=run, observed_at=at, scope=PROXMOX,
                                   subject=subject, kind=Kind.HOST_SEEN, data={"name": d.node}))
        if d.vmid is not None:
            host = [{"type": "integration_id", "value": f"pve-node/{d.host}", "scope": CLUSTER}]
            out.append(Observation(
                collector="proxmox", run=run, observed_at=at, scope=PROXMOX,
                subject=[Identifier(type=IdType.PROXMOX_VMID, value=str(d.vmid), scope=CLUSTER),
                         Identifier(type=IdType.MAC, value=d.mac)],
                kind=Kind.GUEST, data={"name": d.hostname or d.key, "status": "running" if d.online else "stopped",
                                       "host": host}))
    return out
