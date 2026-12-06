from datetime import UTC, datetime, timedelta

import pytest

from scavenger.model.engine import Engine
from scavenger.model.store import open_store
from scavenger.sim.lab import SEGMENT, default_lab, network_scan, proxmox_scan

T0 = datetime(2026, 1, 1, 12, 0, tzinfo=UTC)


class Harness:
    """Drives the engine through scan runs against the simulated lab."""

    def __init__(self, url: str = "sqlite://"):
        self.sessions = open_store(url)
        self.engine = Engine(self.sessions)
        self.lab = default_lab()
        self.n = 0

    def at(self, run_no: int) -> datetime:
        return T0 + timedelta(hours=run_no)

    def scan(self, *, status: str = "ok", skip: frozenset[str] = frozenset(), proxmox: bool = True) -> str:
        self.n += 1
        run, t = f"run-{self.n}", self.at(self.n)
        self.engine.start_run(run, t)
        self.engine.ingest(network_scan(self.lab, run, t, skip=set(skip)))
        self.engine.record_coverage(run, SEGMENT.id, "arp-sweep", status, at=t)
        if proxmox:
            self.engine.ingest(proxmox_scan(self.lab, run, t))
            self.engine.record_coverage(run, "proxmox:lab", "proxmox", "ok", establishes=["guest_placement"], at=t)
        self.engine.finish_run(run, t)
        return run


@pytest.fixture
def h() -> Harness:
    return Harness()
