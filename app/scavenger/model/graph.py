"""The actual-topology view (docs/MODEL.md §3): nodes and edges for the UI, derived from the model."""

from __future__ import annotations

from datetime import datetime

from sqlalchemy import select
from sqlalchemy.orm import Session

from .classify import apply_classification
from .engine import live_entities
from .presence import presence
from .store import Fact, IdentifierRow, Relationship


def display_name(s: Session, entity_id: str, label: str | None) -> str:
    if label:
        return label
    for kind in ("name", "workload"):
        f = s.scalars(select(Fact).where(Fact.entity_id == entity_id, Fact.kind == kind, Fact.open.is_(True))
                      .order_by(Fact.last_seen.desc())).first()
        if f and f.value.get("name"):
            return str(f.value["name"])
    ident = s.scalars(select(IdentifierRow).where(IdentifierRow.entity_id == entity_id,
                                                  IdentifierRow.active.is_(True),
                                                  IdentifierRow.type.in_(["hostname", "ipv4", "mac"]))
                      .order_by(IdentifierRow.type)).first()
    return ident.value if ident else "Unknown device"


def build_graph(s: Session, at: datetime | None = None) -> dict:
    nodes = []
    for ent in live_entities(s):
        apply_classification(s, ent.id)
        p = presence(s, ent.id, at)
        nodes.append({
            "id": ent.id, "type": ent.type, "name": display_name(s, ent.id, ent.label),
            "category": ent.category, "category_reason": ent.category_reason,
            "presence": p.state, "provisional": ent.provisional,
        })
    live = {n["id"] for n in nodes}
    edges = [
        {"type": r.type, "src": r.src, "dst": r.dst}
        for r in s.scalars(select(Relationship).where(Relationship.open.is_(True))).all()
        if r.src in live and r.dst in live
    ]
    return {"nodes": sorted(nodes, key=lambda n: (n["type"], n["name"])), "edges": edges}
