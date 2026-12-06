"""Configuration: sensible defaults, overridable by environment variables. Zero config is the goal."""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path

DEFAULT_PORTS = (21, 22, 23, 53, 80, 443, 445, 554, 1883, 2283, 3000, 5000, 5001, 8000, 8006, 8080, 8081, 8123,
                 8443, 8888, 9000, 9090, 9443, 32400)


def _int(name: str, default: int, lo: int, hi: int) -> int:
    try:
        return max(lo, min(hi, int(os.environ.get(name, default))))
    except ValueError:
        return default


@dataclass(frozen=True)
class Config:
    data_dir: Path = Path("/data")
    port: int = 8088
    interval_minutes: int = 60
    rate_pps: int = 200
    max_hosts: int = 4096
    tcp_ports: tuple[int, ...] = DEFAULT_PORTS
    mdns_seconds: int = 10
    subnets: tuple[str, ...] = ()  # empty = automatic (own networks)
    helper: str = "/usr/local/libexec/scavenger/arpsweep"
    scan_on_start: bool = True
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
        interval_minutes=_int("SCAVENGER_INTERVAL_MINUTES", 60, 5, 1440),
        rate_pps=_int("SCAVENGER_RATE_PPS", 200, 1, 1000),
        max_hosts=_int("SCAVENGER_MAX_HOSTS", 4096, 4, 65536),
        tcp_ports=tuple(p for p in ports if 0 < p < 65536)[:64] or DEFAULT_PORTS,
        mdns_seconds=_int("SCAVENGER_MDNS_SECONDS", 10, 0, 60),
        subnets=subnets,
        helper=os.environ.get("SCAVENGER_ARP_HELPER", "/usr/local/libexec/scavenger/arpsweep"),
        scan_on_start=os.environ.get("SCAVENGER_SCAN_ON_START", "1") != "0",
    )
