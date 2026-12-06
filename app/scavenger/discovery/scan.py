"""One scan run, and the schedule that repeats it (CONCEPT.md §2: the first scan starts by itself)."""

from __future__ import annotations

import asyncio
import functools
import ipaddress
import logging
import random
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta

from ..config import Config
from ..model.engine import Engine
from ..model.observations import Identifier, IdType, Kind, Observation, Scope
from . import collectors
from .scopes import Segment, interface_segments, select_segments

log = logging.getLogger("scavenger.scan")
VERSION = "0.1.0"


@dataclass
class ScanStatus:
    running: bool = False
    last_run: str | None = None
    last_started: datetime | None = None
    last_finished: datetime | None = None
    next_run: datetime | None = None
    devices_found: int = 0
    notes: list[str] = field(default_factory=list)
    segments: list[str] = field(default_factory=list)
    router_networks: list[str] = field(default_factory=list)


class Scanner:
    """Runs zero-config discovery. Collectors are injectable so tests can run without a network."""

    def __init__(self, config: Config, engine: Engine,
                 segments: Callable[[], list[Segment]] = interface_segments,
                 arp: Callable[..., Awaitable[list[tuple[str, str]]]] = collectors.arp_sweep,
                 tcp: Callable[..., Awaitable[list[collectors.OpenPort]]] = collectors.tcp_connect,
                 mdns: Callable[[float], Awaitable[list[collectors.MdnsService]]] = collectors.mdns_browse,
                 rdns: Callable[..., Awaitable[dict[str, str]]] = collectors.reverse_dns,
                 web: Callable[..., Awaitable[list[collectors.WebPage]]] = collectors.web_pages,
                 router: Callable[[str, dict[str, str]], object] | None = None,
                 hypervisor: Callable[[str], object] | None = None,
                 remotes: tuple[Callable[[], object], ...] = ()):
        self.config, self.engine = config, engine
        if tcp is collectors.tcp_connect:  # the real one: paced, per NETWORK-SAFETY.md
            tcp = functools.partial(collectors.tcp_connect, gap=config.port_gap_seconds)
        self._segments, self._arp, self._tcp, self._mdns, self._rdns = segments, arp, tcp, mdns, rdns
        self._ports_checked: dict[str, datetime] = {}  # host -> when its ports were last checked
        self._web = web
        self._router = router  # router_sync.sync bound to its engine and vault, when a router is connected
        self._hypervisor = hypervisor  # hypervisor_sync.sync, likewise
        self._remotes = remotes  # tailscale.sync and cloudflare.sync, likewise
        self.status = ScanStatus()
        self._lock = asyncio.Lock()
        self._wake = asyncio.Event()

    async def run_once(self) -> str | None:
        if self._lock.locked():
            return None  # never overlap scans
        async with self._lock:
            return await self._run()

    async def _run(self) -> str:
        cfg, st = self.config, self.status
        started = datetime.now(UTC)
        run = "scan-" + started.strftime("%Y%m%dT%H%M%SZ") + f"-{random.randrange(16**4):04x}"
        st.running, st.last_run, st.last_started = True, run, started
        self.engine.start_run(run, started)
        try:
            segments, notes = select_segments(self._segments(), cfg.subnets, cfg.max_hosts)
            if not segments:
                notes.append("No home network found to scan. Is the container using host networking?")
            st.segments, st.notes = [s.scope_id for s in segments], notes

            mdns_task = asyncio.create_task(self._safe(self._mdns(cfg.mdns_seconds), []))
            total = 0
            for seg in segments:
                total += await self._scan_segment(run, seg)
            mdns = await mdns_task
            self._ingest_mdns(run, segments, mdns)
            if self._router is not None:
                local = {str(seg.network): seg.scope_id for seg in segments}
                result = await self._safe(asyncio.to_thread(self._router, run, local), None)
                if result is not None:
                    st.router_networks = [n.name for n in result.networks]
                    for scope_id, ips in result.targets.items():
                        total += len(ips)
                        if self.config.probe_routed:  # opt-in: this traffic crosses the router's firewall/IDS
                            await self._check_ports(run, Scope(kind="segment", id=scope_id), ips,
                                                    f"network {scope_id}")
            if self._hypervisor is not None:
                await self._safe(asyncio.to_thread(self._hypervisor, run), None)
            for refresh in self._remotes:
                await self._safe(asyncio.to_thread(refresh), None)
            st.devices_found = total
            return run
        finally:
            finished = datetime.now(UTC)
            self.engine.finish_run(run, finished)
            st.running, st.last_finished = False, finished
            log.info("scan %s finished: %d devices answered", run, st.devices_found)

    async def _scan_segment(self, run: str, seg: Segment) -> int:
        cfg = self.config
        scope = Scope(kind="segment", id=seg.scope_id)
        t = datetime.now(UTC)
        try:
            hosts = await self._arp(cfg.helper, seg.interface, seg.network, cfg.rate_pps)
            status = "ok"
        except Exception as e:  # noqa: BLE001  a failed method is recorded as coverage, never as absence
            log.warning("ARP sweep of %s failed: %s", seg.network, e)
            hosts, status = [], "failed"
        self.engine.record_coverage(run, scope.id, "arp-sweep", status, ["presence", "absence", "mac"], t)
        if status != "ok":
            return 0

        ips = [ip for ip, _ in hosts]
        names = await self._safe(self._rdns(ips), {})
        # Scavenger's own address never answers its own ARP sweep; record it so the map shows "this is Scavenger".
        me = [Identifier(type=IdType.IPV4, value=seg.address, scope=scope.id)]
        obs = [self._obs("routes", run, scope, me, Kind.ROUTE, {"key": "role", "role": "self"})]
        for ip, mac in hosts:
            subject = [Identifier(type=IdType.MAC, value=mac), Identifier(type=IdType.IPV4, value=ip, scope=scope.id)]
            if ip in names:
                subject.append(Identifier(type=IdType.HOSTNAME, value=names[ip], scope=scope.id))
            obs.append(self._obs("arp-sweep", run, scope, subject, Kind.HOST_SEEN, {}))
            if ip in names:
                obs.append(self._obs("dns", run, scope, subject[1:2], Kind.NAME, {"name": names[ip], "source": "dns"}))
            if ip == seg.gateway:
                obs.append(self._obs("routes", run, scope, subject[1:2], Kind.ROUTE,
                                     {"key": "role", "role": "gateway"}))
        self.engine.ingest(obs)

        await self._check_ports(run, scope, ips, str(seg.network))
        return len(hosts)

    async def _check_ports(self, run: str, scope: Scope, ips: list[str], label: str) -> None:
        cfg = self.config
        t = datetime.now(UTC)
        fresh = timedelta(hours=cfg.port_check_hours)
        last_for_scope = self._last_port_check(scope.id)  # survives restarts: from the recorded coverage
        never = datetime.min.replace(tzinfo=UTC)
        ips = [ip for ip in ips if t - max(self._ports_checked.get(ip, never), last_for_scope or never) > fresh
               or (ip not in self._ports_checked and last_for_scope is None)]
        if not ips:
            return  # every host here was checked recently; their open ports are already known
        for ip in ips:
            self._ports_checked[ip] = t
        try:
            open_ports = await self._tcp(ips, cfg.tcp_ports)
            status = "ok"
        except Exception as e:  # noqa: BLE001
            log.warning("TCP check on %s failed: %s", label, e)
            open_ports, status = [], "failed"
        self.engine.record_coverage(run, scope.id, "tcp-connect", status, ["ports"], t)
        self.engine.ingest(
            self._obs("tcp-connect", run, scope, [Identifier(type=IdType.IPV4, value=p.ip, scope=scope.id)],
                      Kind.PORT_OPEN, {"proto": "tcp", "port": p.port}) for p in open_ports)

        targets = [(p.ip, p.port) for p in open_ports if p.port in collectors.WEB_PORTS]
        pages = await self._safe(self._web(targets), [])
        self.engine.ingest(
            self._obs("http", run, scope, [Identifier(type=IdType.IPV4, value=pg.ip, scope=scope.id)], Kind.HTTP_INFO,
                      {"key": f"http/{pg.port}", "port": pg.port, "url": pg.url, "status": pg.status,
                       "title": pg.title, "server": pg.server, "redirect": pg.redirect}) for pg in pages)

    def _ingest_mdns(self, run: str, segments: list[Segment], services: list[collectors.MdnsService]) -> None:
        obs = []
        for svc in services:
            seg = next((s for s in segments if ipaddress.ip_address(svc.ip) in s.network), None)
            if seg is None:
                continue  # only record what belongs to a network we scan
            scope = Scope(kind="segment", id=seg.scope_id)
            subject = [Identifier(type=IdType.IPV4, value=svc.ip, scope=scope.id)]
            obs.append(self._obs("mdns", run, scope, subject, Kind.MDNS_SERVICE,
                                 {"type": svc.type, "name": svc.name, "server": svc.server}))
            if svc.server:
                obs.append(self._obs("mdns", run, scope, subject, Kind.NAME, {"name": svc.server, "source": "mdns"}))
        self.engine.ingest(obs)

    @staticmethod
    def _obs(collector: str, run: str, scope: Scope, subject: list[Identifier], kind: Kind, data: dict) -> Observation:
        return Observation(collector=collector, collector_version=VERSION, run=run, scope=scope, subject=subject,
                           kind=kind, data=data)

    @staticmethod
    async def _safe(coro: Awaitable, default):  # noqa: ANN001, ANN205
        try:
            return await coro
        except Exception as e:  # noqa: BLE001
            log.warning("collector failed: %s", e)
            return default

    # ---- schedule -------------------------------------------------------------------------------------
    def trigger(self) -> None:
        self._wake.set()

    def _last_port_check(self, scope_id: str) -> datetime | None:
        from sqlalchemy import select

        from ..model.store import Coverage
        with self.engine.sessions() as s:
            return s.scalars(select(Coverage.at).where(Coverage.scope == scope_id, Coverage.method == "tcp-connect",
                                                       Coverage.status == "ok").order_by(Coverage.at.desc())).first()

    def _seconds_since_last_scan(self) -> float | None:
        from sqlalchemy import select

        from ..model.store import Run
        with self.engine.sessions() as s:
            last = s.scalars(select(Run.finished_at).where(Run.finished_at.is_not(None))
                             .order_by(Run.finished_at.desc())).first()
        return (datetime.now(UTC) - last).total_seconds() if last else None

    async def schedule(self) -> None:
        interval = self.config.interval_minutes * 60
        since = self._seconds_since_last_scan()
        if self.config.scan_on_start and (since is None or since >= interval):
            await self.run_once()  # restarts and upgrades don't cause an extra scan
        elif since is not None:
            first = max(60.0, interval - since)
            self.status.next_run = datetime.fromtimestamp(datetime.now(UTC).timestamp() + first, UTC)
            try:
                await asyncio.wait_for(self._wake.wait(), first)
            except TimeoutError:
                pass
            self._wake.clear()
            await self.run_once()
        while True:
            delay = interval * random.uniform(0.95, 1.05)  # jitter, so scans don't line up with other jobs
            self.status.next_run = datetime.fromtimestamp(datetime.now(UTC).timestamp() + delay, UTC)
            try:
                await asyncio.wait_for(self._wake.wait(), delay)
            except TimeoutError:
                pass
            self._wake.clear()
            await self.run_once()
