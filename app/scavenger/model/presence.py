"""Presence from coverage, not silence (docs/MODEL.md §4).

Methods differ in what they can prove: an ARP sweep proves presence AND absence on its segment; a router's ARP
table or an API listing proves presence only.

present  seen in the latest successful covering run (or missed fewer than ABSENT_AFTER of them)
absent   not seen in ABSENT_AFTER consecutive successful covering runs
stale    last seen longer ago than its freshness window, without enough successful runs to say "absent"
unknown  never covered by a method that can prove presence
Failed or partial runs never count as a miss.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta

from sqlalchemy import select
from sqlalchemy.orm import Session

from .store import Coverage, Fact, now

ABSENT_AFTER = 3
DEFAULT_FRESHNESS = timedelta(days=1)


@dataclass(frozen=True)
class Presence:
    state: str
    last_seen: datetime | None = None
    misses: int = 0


def presence(s: Session, entity_id: str, at: datetime | None = None,
             freshness: timedelta = DEFAULT_FRESHNESS) -> Presence:
    at = at or now()
    seen = s.scalars(select(Fact).where(Fact.entity_id == entity_id, Fact.kind == "host_seen",
                                        Fact.key == "presence")).all()
    if not seen:
        return Presence("unknown")

    best: Presence | None = None
    for fact in seen:  # one presence fact per scope; the entity is as present as its best scope
        runs = s.scalars(
            select(Coverage).where(Coverage.scope == fact.scope, Coverage.status == "ok")
            .order_by(Coverage.at.desc())
        ).all()
        runs = [c for c in runs if "presence" in (c.establishes or [])]
        if not runs:
            p = Presence("unknown", fact.last_seen)
        else:
            run_ids, misses = [], 0
            # Only an active sweep can prove a device ISN'T there. A router's ARP table forgets quiet devices
            # after ~20 minutes, so its silence proves nothing: such devices fade to "stale", never "absent".
            for c in (c for c in runs if c.method == "arp-sweep" or "absence" in (c.establishes or [])):
                if c.run_id in run_ids:
                    continue
                run_ids.append(c.run_id)
                if c.run_id == fact.last_run or _aware(c.at) <= _aware(fact.last_seen):
                    break
                misses += 1
            if misses >= ABSENT_AFTER:
                p = Presence("absent", fact.last_seen, misses)
            elif at - _aware(fact.last_seen) > freshness:
                p = Presence("stale", fact.last_seen, misses)
            else:
                p = Presence("present", fact.last_seen, misses)
        if best is None or _rank(p) > _rank(best):
            best = p
    return best


def _rank(p: Presence) -> int:
    return {"present": 3, "stale": 2, "absent": 1, "unknown": 0}[p.state]


def _aware(t: datetime) -> datetime:
    from datetime import UTC
    return t if t.tzinfo else t.replace(tzinfo=UTC)
