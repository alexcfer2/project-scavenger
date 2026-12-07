"""Configuration: sensible defaults, overridable by environment variables. Zero config is the goal."""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path

# Network-safety defaults (docs/NETWORK-SAFETY.md): a short list of common service ports, each host checked at
# most once a day, one port at a time with a pause in between, and never across routers unless asked to.
DEFAULT_PORTS = (22, 53, 80, 443, 445, 554, 1883, 5000, 5001, 8006, 8080, 8123, 8443, 9000)


def _int(name: str, default: int, lo: int, hi: int) -> int:
    try:
        return max(lo, min(hi, int(os.environ.get(name, default))))
    except ValueError:
        return default


@dataclass(frozen=True)
class Config:
    data_dir: Path = Path("/data")
    port: int = 8088
    https_port: int = 8089  # 0: no HTTPS
    interval_minutes: int = 60
    rate_pps: int = 200
    max_hosts: int = 4096
    tcp_ports: tuple[int, ...] = DEFAULT_PORTS
    mdns_seconds: int = 10
    subnets: tuple[str, ...] = ()  # empty = automatic (own networks)
    helper: str = "/usr/local/libexec/scavenger/arpsweep"
    scan_on_start: bool = True
    port_check_hours: int = 24  # how often each host's ports are checked again
    port_gap_seconds: float = 8.0  # pause between two ports on the same host
    probe_routed: bool = False  # port-check networks behind the router (firewall/IDS sees it): opt-in
    extra: dict = field(default_factory=dict)

    @property
    def db_url(self) -> str:
        return f"sqlite:///{self.data_dir / 'scavenger.db'}"


def from_env() -> Config:
    ports = tuple(int(p) for p in os.environ.get("SCAVENGER_TCP_PORTS", "").split(",") if p.strip().isdigit())
    subnets = tuple(s.strip() for s in os.environ.get("SCAVENGER_SUBNETS", "").split(",") if s.strip())
    return Config(
        data_dir=Path(os.environ.get("SCAVENGER_DATA", "/data")),
        port=_int("SCAVENGER_PORT", 8088, 1, 65535),
        https_port=_int("SCAVENGER_HTTPS_PORT", 8089, 0, 65535),
        interval_minutes=_int("SCAVENGER_INTERVAL_MINUTES", 60, 5, 1440),
        rate_pps=_int("SCAVENGER_RATE_PPS", 200, 1, 1000),
        max_hosts=_int("SCAVENGER_MAX_HOSTS", 4096, 4, 65536),
        tcp_ports=tuple(p for p in ports if 0 < p < 65536)[:64] or DEFAULT_PORTS,
        mdns_seconds=_int("SCAVENGER_MDNS_SECONDS", 10, 0, 60),
        subnets=subnets,
        helper=os.environ.get("SCAVENGER_ARP_HELPER", "/usr/local/libexec/scavenger/arpsweep"),
        scan_on_start=os.environ.get("SCAVENGER_SCAN_ON_START", "1") != "0",
        port_check_hours=_int("SCAVENGER_PORT_CHECK_HOURS", 24, 1, 24 * 30),
        port_gap_seconds=float(_int("SCAVENGER_PORT_GAP_SECONDS", 8, 1, 120)),
        probe_routed=os.environ.get("SCAVENGER_PROBE_ROUTED", "0") == "1",
    )
