"""Which networks to scan: by default, the private IPv4 networks this host is directly on.

Virtual interfaces (Docker bridges, VPNs, loopback) are skipped; internet ranges are never scanned
(THREAT-MODEL.md §4.4).
"""

from __future__ import annotations

import fcntl
import ipaddress
import socket
import struct
from dataclasses import dataclass

SKIP_PREFIXES = ("lo", "docker", "br-", "veth", "virbr", "tailscale", "wg", "tun", "tap", "zt", "cni", "flannel")
SIOCGIFADDR, SIOCGIFNETMASK = 0x8915, 0x891B


@dataclass(frozen=True)
class Segment:
    interface: str
    address: str
    network: ipaddress.IPv4Network
    gateway: str | None = None

    @property
    def scope_id(self) -> str:
        return f"{self.interface}:{self.network}"


HOME_RANGES = tuple(ipaddress.ip_network(n) for n in ("10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16"))


def is_scannable(net: ipaddress.IPv4Network) -> bool:
    """Only RFC 1918 home/office ranges (the same rule the ARP helper enforces)."""
    return any(net.subnet_of(r) for r in HOME_RANGES)


def _ioctl_addr(sock: socket.socket, name: str, req: int) -> str | None:
    try:
        raw = fcntl.ioctl(sock.fileno(), req, struct.pack("256s", name.encode()[:15]))
        return socket.inet_ntoa(raw[20:24])
    except OSError:
        return None


def default_gateways(route_table: str = "/proc/net/route") -> dict[str, str]:
    """Interface -> default gateway IPv4, from the kernel routing table."""
    gws: dict[str, str] = {}
    try:
        with open(route_table) as f:
            next(f)
            for line in f:
                parts = line.split()
                if len(parts) >= 3 and parts[1] == "00000000" and parts[2] != "00000000":
                    gws.setdefault(parts[0], socket.inet_ntoa(struct.pack("<I", int(parts[2], 16))))
    except (OSError, ValueError, StopIteration):
        pass
    return gws


def interface_segments() -> list[Segment]:
    out = []
    gateways = default_gateways()
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
        for _, name in socket.if_nameindex():
            if name.startswith(SKIP_PREFIXES):
                continue
            addr, mask = _ioctl_addr(s, name, SIOCGIFADDR), _ioctl_addr(s, name, SIOCGIFNETMASK)
            if not addr or not mask:
                continue
            net = ipaddress.ip_network(f"{addr}/{mask}", strict=False)
            gw = gateways.get(name)
            out.append(Segment(name, addr, net, gw if gw and ipaddress.ip_address(gw) in net else None))
    return out


def select_segments(segments: list[Segment], wanted: tuple[str, ...],
                    max_hosts: int) -> tuple[list[Segment], list[str]]:
    """Returns the segments to sweep, and plain-language notes about anything skipped."""
    notes, chosen = [], []
    wanted_nets = [ipaddress.ip_network(w, strict=False) for w in wanted]
    for seg in segments:
        if wanted_nets and not any(seg.network.overlaps(w) for w in wanted_nets):
            continue
        if not is_scannable(seg.network):
            notes.append(f"Skipped {seg.network} on {seg.interface}: not a private home network range.")
            continue
        if seg.network.num_addresses > max_hosts:
            notes.append(f"Skipped {seg.network} on {seg.interface}: larger than {max_hosts} addresses "
                         "(raise SCAVENGER_MAX_HOSTS to include it).")
            continue
        if seg.network.prefixlen > 30:
            continue
        chosen.append(seg)
    return chosen, notes
