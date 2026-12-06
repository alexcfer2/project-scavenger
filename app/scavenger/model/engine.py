"""Ingestion: observations -> identity -> fact and relationship intervals, plus runs and coverage.

Collectors never call this with partial trust: every observation is validated (observations.py) first.
"""

from __future__ import annotations

from collections.abc import Iterable
from datetime import datetime

from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker

from .identity import EXCLUSIVE_TYPES, Resolution, resolve, strength_of
from .observations import Identifier, IdType, Kind, Observation
from .store import Coverage, Entity, Fact, IdentifierRow, Relationship, Run, now


class Engine:
    def __init__(self, sessions: sessionmaker[Session]):
        self.sessions = sessions

    # ---- runs and coverage -------------------------------------------------------------------------
    def start_run(self, run_id: str, at: datetime | None = None) -> None:
        with self.sessions.begin() as s:
            s.add(Run(id=run_id, started_at=at or now()))

    def finish_run(self, run_id: str, at: datetime | None = None) -> None:
        with self.sessions.begin() as s:
            s.get(Run, run_id).finished_at = at or now()

    def record_coverage(self, run_id: str, scope: str, method: str, status: str,
                        establishes: Iterable[str] = ("presence",), at: datetime | None = None) -> None:
        with self.sessions.begin() as s:
            s.add(Coverage(run_id=run_id, scope=scope, method=method, status=status,
                           establishes=list(establishes), at=at or now()))

    # ---- observations ------------------------------------------------------------------------------
    def ingest(self, observations: Iterable[Observation]) -> list[Resolution]:
        results = []
        with self.sessions.begin() as s:
            for obs in observations:
                results.append(self._ingest_one(s, obs))
        return results

    def _ingest_one(self, s: Session, obs: Observation) -> Resolution:
        res = resolve(s, obs)
        if res.entity_id is None:
            return res
        eid = res.entity_id
        for ident in obs.subject:
            _attach_identifier(s, eid, ident, obs)
        _record_facts(s, eid, obs)
        if obs.kind in (Kind.GUEST, Kind.CONTAINER):
            host = obs.data.get("host")
            if isinstance(host, list) and host:
                host_obs = obs.model_copy(update={
                    "subject": [Identifier(**h) for h in host[:16]], "kind": Kind.HOST_SEEN, "data": {}})
                host_res = resolve(s, host_obs)
                if host_res.entity_id:
                    for ident in host_obs.subject:
                        _attach_identifier(s, host_res.entity_id, ident, host_obs)
                    _set_parent(s, "HOSTS", host_res.entity_id, eid, obs)
        return res


def _attach_identifier(s: Session, eid: str, ident: Identifier, obs: Observation) -> None:
    t = obs.observed_at
    rows = s.scalars(select(IdentifierRow).where(
        IdentifierRow.type == ident.type.value, IdentifierRow.value == ident.value,
        IdentifierRow.scope == ident.scope, IdentifierRow.active.is_(True))).all()
    mine = None
    for row in rows:
        if row.entity_id == eid:
            mine = row
        elif ident.type in EXCLUSIVE_TYPES:
            row.active = False  # e.g. DHCP gave this address to another device
            if ident.type in (IdType.IPV4, IdType.IPV6):
                _close_facts(s, row.entity_id, "address", f"{ident.type.value}/{ident.value}")
    if mine:
        mine.last_seen = max(mine.last_seen, t)
    else:
        s.add(IdentifierRow(entity_id=eid, type=ident.type.value, value=ident.value, scope=ident.scope,
                            strength=strength_of(ident).name.lower(), first_seen=t, last_seen=t,
                            source=obs.collector))
    if ident.type in (IdType.IPV4, IdType.IPV6):
        _upsert_fact(s, eid, "address", f"{ident.type.value}/{ident.value}", {"address": ident.value}, obs)


def _fact_key(obs: Observation) -> tuple[str, dict]:
    d = obs.data
    match obs.kind:
        case Kind.HOST_SEEN:
            return "presence", {}
        case Kind.PORT_OPEN | Kind.SERVICE:
            return f"{d.get('proto', 'tcp')}/{d.get('port')}", d
        case Kind.NAME:
            return f"name/{d.get('source', obs.collector)}", d
        case Kind.MDNS_SERVICE:
            return f"mdns/{d.get('type', '')}", d
        case Kind.INTERFACE:
            return f"if/{d.get('mac') or d.get('name', '')}", d
        case Kind.GUEST | Kind.CONTAINER:
            return "workload", {k: v for k, v in d.items() if k != "host"}
        case _:
            return str(d.get("key", obs.kind.value)), d


def _record_facts(s: Session, eid: str, obs: Observation) -> None:
    key, value = _fact_key(obs)
    _upsert_fact(s, eid, obs.kind.value, key, value, obs)
    if obs.kind is not Kind.HOST_SEEN and obs.scope.kind == "segment":
        _upsert_fact(s, eid, "host_seen", "presence", {}, obs)  # any reply on a segment proves presence there


def _upsert_fact(s: Session, eid: str, kind: str, key: str, value: dict, obs: Observation) -> None:
    t = obs.observed_at
    current = s.scalars(select(Fact).where(Fact.entity_id == eid, Fact.kind == kind, Fact.key == key,
                                           Fact.scope == obs.scope.id, Fact.open.is_(True))).first()
    if current and current.value == value:
        current.last_seen = max(current.last_seen, t)
        current.last_run = obs.run
        current.times_seen += 1
        if obs.collector not in current.sources:
            current.sources = [*current.sources, obs.collector]
        return
    if current:
        current.open = False  # the value changed: close the old interval, open a new one
    s.add(Fact(entity_id=eid, kind=kind, key=key, value=value, scope=obs.scope.id, first_seen=t,
               last_seen=t, last_run=obs.run, sources=[obs.collector]))


def _close_facts(s: Session, eid: str, kind: str, key: str) -> None:
    for f in s.scalars(select(Fact).where(Fact.entity_id == eid, Fact.kind == kind, Fact.key == key,
                                          Fact.open.is_(True))).all():
        f.open = False


def _set_parent(s: Session, rel: str, parent: str, child: str, obs: Observation) -> None:
    """A child has one parent of this type (a guest runs on one host): moving closes the old link."""
    t = obs.observed_at
    for r in s.scalars(select(Relationship).where(Relationship.type == rel, Relationship.dst == child,
                                                  Relationship.open.is_(True))).all():
        if r.src == parent:
            r.last_seen = max(r.last_seen, t)
            return
        r.open = False
    s.add(Relationship(type=rel, src=parent, dst=child, first_seen=t, last_seen=t, sources=[obs.collector]))


def live_entities(s: Session) -> list[Entity]:
    return list(s.scalars(select(Entity).where(Entity.merged_into.is_(None))).all())
