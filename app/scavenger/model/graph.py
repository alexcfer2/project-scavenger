"""The actual-topology view (docs/MODEL.md §3): nodes and edges for the UI, derived from the model."""

from __future__ import annotations

import re
from datetime import datetime, timedelta

from sqlalchemy import select
from sqlalchemy.orm import Session

from .classify import apply_classification, product, signature, web_links
from .engine import live_entities
from .presence import presence
from .store import Fact, IdentifierRow, Relationship

LOCAL_SUFFIXES = (".localdomain", ".local", ".lan", ".home", ".home.arpa", ".internal")
# DNS and DHCP names are usually chosen by people; mDNS ones often aren't.
NAME_PREFERENCE = ("name/dns", "name/dhcp", "name/mdns")


_MACHINE_MADE = re.compile(r"^[0-9a-f]{12,}(-[a-z0-9]+)?$|^[0-9a-f]{8}-[0-9a-f]{4}-", re.IGNORECASE)


def is_useful_name(name: str) -> bool:
    """Skip names no person chose, like Home Assistant's random mDNS host "85695cd6ecb8...-hap"."""
    return bool(name) and not _MACHINE_MADE.match(tidy(name))


def tidy(name: str) -> str:
    for suffix in LOCAL_SUFFIXES:
        if name.lower().endswith(suffix) and len(name) > len(suffix):
            return name[: -len(suffix)]
    return name


def display_name(s: Session, entity_id: str, label: str | None) -> str:
    if label:
        return label
    facts = s.scalars(select(Fact).where(Fact.entity_id == entity_id, Fact.kind.in_(["name", "guest", "container"]),
                                         Fact.open.is_(True)).order_by(Fact.last_seen.desc())).all()
    ranked = sorted(facts, key=lambda f: NAME_PREFERENCE.index(f.key) if f.key in NAME_PREFERENCE else 99)
    for f in ranked:
        if is_useful_name(str(f.value.get("name", ""))):
            return tidy(str(f.value["name"]))
    ident = s.scalars(select(IdentifierRow).where(IdentifierRow.entity_id == entity_id,
                                                  IdentifierRow.active.is_(True),
                                                  IdentifierRow.type.in_(["hostname", "ipv4", "mac"]))
                      .order_by(IdentifierRow.type)).first()
    if ident and ident.type == "hostname" and not is_useful_name(ident.value):
        ident = s.scalars(select(IdentifierRow).where(IdentifierRow.entity_id == entity_id,
                                                      IdentifierRow.active.is_(True),
                                                      IdentifierRow.type == "ipv4")).first() or ident
    return tidy(ident.value) if ident else "Unknown device"


MOVED = timedelta(hours=2, minutes=30)  # a couple of scans
QUIET = timedelta(days=1)


def networks_of(s: Session) -> dict[str, list[str]]:
    """The networks each device is on now. Finding one somewhere new says it left the old place, once it hasn't been
    seen there for a couple of scans; one with several network cards gets a day, as one of them may just be quiet."""
    seen: dict[str, dict[str, datetime]] = {}
    for f in s.scalars(select(Fact).where(Fact.kind == "host_seen", Fact.open.is_(True))):
        scopes = seen.setdefault(f.entity_id, {})
        scopes[f.scope] = max(f.last_seen, scopes.get(f.scope, f.last_seen))
    cards: dict[str, set[str]] = {}
    for r in s.scalars(select(IdentifierRow).where(IdentifierRow.type == "mac", IdentifierRow.active.is_(True))):
        cards.setdefault(r.entity_id, set()).add(r.value)
    routers = {f.entity_id for f in s.scalars(select(Fact).where(Fact.kind == "route", Fact.open.is_(True)))
               if f.value.get("role") == "gateway"}  # on every network, however rarely it's noticed there
    out = {}
    for eid, scopes in seen.items():
        real = [t for scope, t in scopes.items() if "/" in scope]  # networks, not systems that merely list it
        patience = MOVED if len(cards.get(eid, ())) <= 1 else QUIET
        now_on = [scope for scope, t in scopes.items()
                  if eid in routers or "/" not in scope or max(real) - t <= patience]
        out[eid] = sorted(now_on, key=lambda scope: ("/" not in scope, scope))
    return out


def build_graph(s: Session, at: datetime | None = None) -> dict:
    nodes, networks = [], networks_of(s)
    for ent in live_entities(s):
        apply_classification(s, ent.id)
        p = presence(s, ent.id, at)
        nodes.append({
            "id": ent.id, "type": ent.type, "name": display_name(s, ent.id, ent.label),
            "category": ent.category, "category_reason": ent.category_reason,
            "presence": p.state, "provisional": ent.provisional,
            "product": (found := product(s, ent.id)) and found[0],
            "web_url": (links := web_links(s, ent.id)) and links[0]["url"] or None,
            "gateway": "gateway" in signature(s, ent.id)["roles"],
            "networks": networks.get(ent.id, []),
        })
    live = {n["id"] for n in nodes}
    names = {n["id"]: n["name"] for n in nodes}
    for r in s.scalars(select(Relationship).where(Relationship.open.is_(True), Relationship.type == "HOSTS")).all():
        guest = next((n for n in nodes if n["id"] == r.dst), None)
        if guest and r.src in names:
            workload = s.scalars(select(Fact).where(Fact.entity_id == r.dst, Fact.kind.in_(["guest", "container"]),
                                                    Fact.open.is_(True))).first()
            w = workload.value if workload else {}
            guest["host"] = {"id": r.src, "name": names[r.src], "kind": w.get("kind"), "vmid": w.get("vmid"),
                             "status": w.get("status")}
    edges = [
        {"type": r.type, "src": r.src, "dst": r.dst}
        for r in s.scalars(select(Relationship).where(Relationship.open.is_(True))).all()
        if r.src in live and r.dst in live
    ]
    return {"nodes": sorted(nodes, key=lambda n: (n["type"], n["name"])), "edges": edges}
