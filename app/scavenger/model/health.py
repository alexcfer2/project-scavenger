"""How well each device answers, from its pings. Nothing is said about a device that has never answered any."""

from __future__ import annotations

from datetime import datetime, timedelta

from sqlalchemy import case, func, select
from sqlalchemy.orm import Session

from .store import PingBucket, Setting, now

RECENT, USUAL = timedelta(hours=6), timedelta(days=7)
OFF_AFTER = timedelta(minutes=30)
ALWAYS_ON = {"router", "firewall", "switch", "access_point", "hypervisor", "nas", "server", "camera"}
SLEEPS = {"phone", "tablet"}  # they nap to save battery, so missed pings mean nothing
LOSS, BAD_LOSS = 5.0, 15.0


def view(s: Session, graph: dict, at: datetime | None = None) -> dict[str, dict]:
    at = at or now()
    ok = PingBucket.got > 0
    # Loss is counted only while a device is there at all: being switched off isn't a bad connection.
    recent = {r[0]: r for r in s.execute(select(
        PingBucket.entity_id, func.sum(case((ok, PingBucket.sent), else_=0)), func.sum(PingBucket.got),
        func.sum(PingBucket.total_ms)).where(PingBucket.at > at - RECENT).group_by(PingBucket.entity_id))}
    week = {r[0]: r for r in s.execute(select(
        PingBucket.entity_id, func.sum(PingBucket.got), func.sum(PingBucket.total_ms),
        func.max(case((ok, PingBucket.at))), func.max(PingBucket.at), func.min(PingBucket.at))
        .where(PingBucket.at > at - USUAL).group_by(PingBucket.entity_id))}
    out = {}
    for n in graph["nodes"]:
        w = week.get(n["id"])
        if not w or not w[1]:
            continue
        usual, last_ok, last, first = w[2] / w[1], _time(w[3]), _time(w[4]), _time(w[5])
        _, sent, got, total = recent.get(n["id"], (None, 0, 0, 0.0))
        ms = total / got if got else None
        loss = 100 * (1 - got / sent) if sent else 0.0
        state, why = "good", None
        if last - last_ok >= OFF_AFTER:
            state, why = "off", "stopped answering"
        elif n["category"] in SLEEPS:
            pass
        elif sent >= 30 and loss >= LOSS:
            state, why = "poor" if loss >= BAD_LOSS else "fair", "dropping"
        elif ms and last - first > timedelta(days=2) and ms > max(3 * usual, usual + 30):
            state, why = "fair", "slower than usual"
        out[n["id"]] = {"state": state, "why": why, "ms": round(ms, 1) if ms is not None else None,
                        "loss": round(loss, 1), "usual": round(usual, 1), "last_ok": last_ok.isoformat()}
    return out


def quiet(s: Session, graph: dict) -> set[str]:
    """Kept-on devices that stopped answering: half an hour's warning instead of three scans'. None if most did at
    once: then it's Scavenger that lost its connection, or the network itself, and naming every device helps nobody."""
    tracking = s.get(Setting, "health")
    if not tracking or not tracking.value.get("ping"):
        return set()
    v = view(s, graph)
    kept_on = {n["id"] for n in graph["nodes"] if n["category"] in ALWAYS_ON and n["id"] in v}
    off = {e for e in kept_on if v[e]["state"] == "off"}
    return set() if len(off) > 3 and len(off) > len(kept_on) / 2 else off


def _time(v: datetime | str) -> datetime:
    from datetime import UTC
    t = datetime.fromisoformat(v) if isinstance(v, str) else v
    return t if t.tzinfo else t.replace(tzinfo=UTC)


def history(s: Session, entity_id: str, hours: int, at: datetime | None = None) -> list[dict]:
    """Evenly spaced points, oldest first. `ms` is None where nothing answered; gaps are times without checks."""
    at = at or now()
    step = 900 if hours <= 24 else 3600 if hours <= 168 else 4 * 3600
    merged: dict[int, list[float]] = {}
    for b in s.scalars(select(PingBucket).where(PingBucket.entity_id == entity_id,
                                                PingBucket.at > at - timedelta(hours=hours))):
        m = merged.setdefault(int(b.at.timestamp()) // step * step, [0, 0, 0.0])
        m[0] += b.sent
        m[1] += b.got
        m[2] += b.total_ms
    return [{"t": t, "ms": round(total / got, 1) if got else None, "lost": round(100 * (1 - got / sent), 1)}
            for t, (sent, got, total) in sorted(merged.items())]


def notable(v: dict[str, dict], graph: dict) -> dict[str, list[dict]]:
    """Devices worth mentioning: kept-on ones that went quiet, and bad connections."""
    nodes = {n["id"]: n for n in graph["nodes"]}
    off = [nodes[e] for e, h in v.items() if h["state"] == "off" and nodes[e]["category"] in ALWAYS_ON]
    bad = [nodes[e] for e, h in v.items() if h["why"] == "dropping"
           and nodes[e]["category"] != "unknown"]
    return {"off": off, "bad": sorted(bad, key=lambda n: -v[n["id"]]["loss"])}
