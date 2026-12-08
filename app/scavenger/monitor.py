"""Network health over time: pings, and internet speed. Both off until switched on (NETWORK-SAFETY.md).

Pings: every device Scavenger knows, three pings about every five minutes, spread evenly so there is never a burst.
A device that never answers pings is left alone for hours at a time. Only private addresses (the helper refuses others).
Internet speed: a capped download and upload from speed.cloudflare.com, when asked or once a night.
"""

from __future__ import annotations

import asyncio
import logging
import os
import random
import time
from collections.abc import Awaitable, Callable
from datetime import datetime, timedelta

import httpx
from sqlalchemy import delete, select

from .integrations.docker import address, own_address
from .model.engine import Engine, live_entities
from .model.store import PingBucket, Setting, SpeedTest, now

log = logging.getLogger("scavenger.monitor")
HELPER = "/usr/local/libexec/scavenger/pinger"
KEY = "health"
ROUND, COUNT, GAP_MS = 300.0, 3, 400
BUCKET, KEEP, KEEP_TESTS = timedelta(minutes=15), timedelta(days=30), timedelta(days=365)
QUIET_AFTER, QUIET_FOR = 3, 6 * 3600.0
SPEED_HOST = "https://speed.cloudflare.com"
DOWN_SECONDS, DOWN_BYTES, UP_SECONDS, UP_BYTES = 6.0, 300_000_000, 5.0, 100_000_000

Pinger = Callable[[str], Awaitable[list[float | None]]]


class MonitorError(RuntimeError):
    pass


async def ping(ip: str) -> list[float | None]:
    try:
        proc = await asyncio.create_subprocess_exec(
            HELPER, ip, str(COUNT), str(GAP_MS), stdin=asyncio.subprocess.DEVNULL,
            stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE)
    except OSError as e:
        raise MonitorError("The ping helper is missing.") from e
    try:
        out, err = await asyncio.wait_for(proc.communicate(), 15)
    except TimeoutError as e:
        proc.kill()
        raise MonitorError("The ping helper got stuck.") from e
    if proc.returncode != 0:
        why = err.decode(errors="replace")
        if "no route" in why or "private" in why:
            return [None] * COUNT
        raise MonitorError("The ping helper couldn't start: " + why.strip()[:120])
    return parse(out.decode(errors="replace"))


def parse(text: str) -> list[float | None]:
    out: list[float | None] = []
    for line in text.split()[:5]:
        try:
            v = float(line)
            out.append(v if 0 <= v < 5000 else None)
        except ValueError:
            out.append(None)
    return out


def bucket(at: datetime) -> datetime:
    return at.replace(minute=at.minute // 15 * 15, second=0, microsecond=0)


class Monitor:
    def __init__(self, engine: Engine, pinger: Pinger = ping, transport: httpx.AsyncBaseTransport | None = None):
        self.sessions, self.pinger, self.transport = engine.sessions, pinger, transport
        self.error: str | None = None
        self.testing = False
        self._misses: dict[str, int] = {}
        self._until: dict[str, float] = {}

    # ---- settings
    def settings(self) -> dict:
        with self.sessions() as s:
            row = s.get(Setting, KEY)
            return {"ping": False, "daily": False} | (dict(row.value) if row else {})

    def set(self, **changes: bool | int) -> None:
        with self.sessions.begin() as s:
            row = s.get(Setting, KEY)
            if row is None:
                row = Setting(key=KEY, value={})
                s.add(row)
            row.value = {**row.value, **changes}

    # ---- pings
    def targets(self) -> list[tuple[str, str]]:
        with self.sessions() as s:
            found = [(e.id, ip) for e in live_entities(s) if (ip := address(s, e.id))]
        t = time.monotonic()
        return [(e, ip) for e, ip in found if self._until.get(e, 0) <= t and own_address(ip) != ip]

    def record(self, eid: str, results: list[float | None], at: datetime | None = None) -> None:
        at = at or now()
        good = [r for r in results if r is not None]
        with self.sessions.begin() as s:
            if not good:
                known = s.scalars(select(PingBucket.at).where(
                    PingBucket.entity_id == eid, PingBucket.got > 0,
                    PingBucket.at > at - timedelta(days=7)).limit(1)).first()
                if known is None:  # has never answered: it may just ignore pings, so silence means nothing
                    self._misses[eid] = self._misses.get(eid, 0) + 1
                    if self._misses[eid] >= QUIET_AFTER:
                        self._until[eid] = time.monotonic() + QUIET_FOR
                    return
            else:
                self._misses.pop(eid, None)
            key = (eid, bucket(at))
            row = s.get(PingBucket, key)
            if row is None:
                row = PingBucket(entity_id=eid, at=key[1], sent=0, got=0, total_ms=0.0, worst_ms=0.0)
                s.add(row)
            row.sent += len(results)
            row.got += len(good)
            row.total_ms += sum(good)
            row.worst_ms = max([row.worst_ms, *good])

    def prune(self) -> None:
        with self.sessions.begin() as s:
            s.execute(delete(PingBucket).where(PingBucket.at < now() - KEEP))
            s.execute(delete(SpeedTest).where(SpeedTest.at < now() - KEEP_TESTS))

    async def one_round(self, seconds: float = ROUND) -> int:
        todo = await asyncio.to_thread(self.targets)
        random.shuffle(todo)
        gap = seconds / max(len(todo), 1)
        for eid, ip in todo:
            began = time.monotonic()
            if not await asyncio.to_thread(lambda: self.settings()["ping"]):
                break
            results = await self.pinger(ip)
            if results:
                await asyncio.to_thread(self.record, eid, results)
            await asyncio.sleep(max(0.0, gap - (time.monotonic() - began)))
        self.error = None
        return len(todo)

    async def schedule(self) -> None:
        pruned = 0.0
        while True:
            try:
                if time.monotonic() - pruned > 86400 or not pruned:
                    await asyncio.to_thread(self.prune)
                    pruned = time.monotonic()
                if (await asyncio.to_thread(self.settings))["ping"] and await self.one_round():
                    continue
            except asyncio.CancelledError:
                raise
            except Exception as e:  # noqa: BLE001  a bad round must not end tracking
                self.error = str(e) if isinstance(e, MonitorError) else "Something went wrong; trying again."
                log.warning("ping round failed: %s", e)
            await asyncio.sleep(20)

    # ---- internet speed
    async def internet(self) -> dict:
        if self.testing:
            raise MonitorError("A test is already running.")
        self.testing = True
        try:
            async with httpx.AsyncClient(base_url=SPEED_HOST, timeout=15.0, transport=self.transport,
                                         headers={"User-Agent": "Scavenger"}) as http:
                delays = []
                for _ in range(5):
                    t = time.monotonic()
                    (await http.get("/__down", params={"bytes": 0})).raise_for_status()
                    delays.append((time.monotonic() - t) * 1000)
                down = await self._flow(http, DOWN_SECONDS, DOWN_BYTES, self._pull)
                up = await self._flow(http, UP_SECONDS, UP_BYTES, self._push)
        except httpx.HTTPError as e:
            raise MonitorError("Couldn't reach the speed test on the internet. Try again later.") from e
        finally:
            self.testing = False
        result = {"down": round(down, 1), "up": round(up, 1), "ping": round(sorted(delays[1:])[2], 1)}
        if not result["down"]:
            raise MonitorError("The speed test didn't get an answer. Try again later.")
        with self.sessions.begin() as s:
            s.add(SpeedTest(kind="internet", entity_id=None, at=now(), **result))
        return result

    @staticmethod
    async def _pull(http: httpx.AsyncClient, seen: Callable[[int], bool]) -> None:
        async with http.stream("GET", "/__down", params={"bytes": 25_000_000}) as r:
            r.raise_for_status()
            async for chunk in r.aiter_raw(262144):
                if not seen(len(chunk)):
                    return

    @staticmethod
    async def _push(http: httpx.AsyncClient, seen: Callable[[int], bool]) -> None:
        block = os.urandom(65536)
        going = True

        async def body():  # noqa: ANN202
            nonlocal going
            for _ in range(64):
                yield block
                going = seen(len(block))
                if not going:
                    return
        (await http.post("/__up", content=body())).raise_for_status()

    @staticmethod
    async def _flow(http: httpx.AsyncClient, seconds: float, limit: int, one) -> float:  # noqa: ANN001
        """Mbit/s over four connections, ignoring the first second while they get going."""
        began, total, counted, first = time.monotonic(), 0, 0, None

        def seen(n: int) -> bool:
            nonlocal total, counted, first
            t = time.monotonic() - began
            total += n
            if t >= 1.0:
                first = t if first is None else first
                counted += n
            return t < seconds and total < limit

        async def worker() -> None:
            while time.monotonic() - began < seconds and total < limit:
                before = total
                await one(http, seen)
                if total == before:
                    return  # nothing came: don't spin

        await asyncio.gather(*(worker() for _ in range(4)))
        took = time.monotonic() - began
        if first is not None and took - first > 0.5:
            return counted * 8 / 1e6 / (took - first)
        return total * 8 / 1e6 / max(took, 0.001)

    async def nightly(self) -> None:
        """Once a night, some time after 3 am, if switched on."""
        while True:
            await asyncio.sleep(random.uniform(600, 1500))
            try:
                if self.due(self.local()):
                    await self.internet()
            except asyncio.CancelledError:
                raise
            except Exception as e:  # noqa: BLE001  one bad night must not end them all
                log.warning("nightly speed test: %s", e)

    def local(self) -> datetime:
        """The time where you are, as your browser told us: the container's own clock is usually on UTC."""
        offset = self.settings().get("offset")
        return now() + timedelta(minutes=offset) if isinstance(offset, int) else datetime.now().astimezone()

    def due(self, local: datetime) -> bool:
        if not self.settings()["daily"] or not 3 <= local.hour < 5:
            return False
        with self.sessions() as s:
            last = s.scalars(select(SpeedTest.at).where(SpeedTest.kind == "internet")
                             .order_by(SpeedTest.at.desc())).first()
        return last is None or now() - last > timedelta(hours=12)
