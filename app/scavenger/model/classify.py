"""Device classification (docs/MODEL.md §3): user label > integration > signature > heuristic.

M1 has the heuristic layer only: ports and mDNS service types. Local learning from labels and the
community catalogue come later; both reuse `signature()`.
"""

from __future__ import annotations

from dataclasses import dataclass

from sqlalchemy import select
from sqlalchemy.orm import Session

from .store import Entity, Fact


@dataclass(frozen=True)
class Rule:
    category: str
    confidence: float
    reason: str
    ports: frozenset[int] = frozenset()  # all must be open
    mdns: frozenset[str] = frozenset()  # any must be advertised


RULES = [
    Rule("hypervisor", 0.9, "Proxmox web interface (port 8006)", ports=frozenset({8006})),
    Rule("camera", 0.8, "video streaming (RTSP, port 554)", ports=frozenset({554})),
    Rule("printer", 0.85, "advertises printing",
         mdns=frozenset({"_ipp._tcp", "_printer._tcp", "_pdl-datastream._tcp"})),
    Rule("tv_media", 0.8, "advertises casting", mdns=frozenset({"_googlecast._tcp", "_airplay._tcp", "_raop._tcp"})),
    Rule("server", 0.75, "Home Assistant", mdns=frozenset({"_home-assistant._tcp"})),
    Rule("server", 0.7, "Home Assistant web interface (port 8123)", ports=frozenset({8123})),
    Rule("nas", 0.7, "file sharing and a NAS web interface (ports 445, 5000)", ports=frozenset({445, 5000})),
    Rule("iot_other", 0.5, "speaks MQTT only (port 1883)", ports=frozenset({1883})),
    Rule("router", 0.6, "DNS and a web interface (ports 53, 80)", ports=frozenset({53, 80})),
]


def signature(s: Session, entity_id: str) -> dict:
    facts = s.scalars(select(Fact).where(Fact.entity_id == entity_id, Fact.open.is_(True))).all()
    ports = sorted({int(f.value["port"]) for f in facts
                    if f.kind == "port_open" and str(f.value.get("port", "")).isdigit()})
    mdns = sorted({str(f.value.get("type", "")).removesuffix(".local.").removesuffix(".") for f in facts
                   if f.kind == "mdns_service"})
    return {"tcp_ports": ports, "mdns_types": [m for m in mdns if m]}


def classify(s: Session, entity_id: str) -> tuple[str, float, str]:
    ent = s.get(Entity, entity_id)
    if ent.label and ent.category != "unknown" and ent.category_reason.startswith("user"):
        return ent.category, 1.0, ent.category_reason
    if ent.type == "guest":
        return "server", 0.6, "virtual machine or container on a hypervisor"
    sig = signature(s, entity_id)
    ports, mdns = set(sig["tcp_ports"]), set(sig["mdns_types"])
    for rule in RULES:
        if rule.ports and not rule.ports <= ports:
            continue
        if rule.mdns and not (rule.mdns & mdns):
            continue
        return rule.category, rule.confidence, rule.reason
    return "unknown", 0.0, "not enough information yet"


def apply_classification(s: Session, entity_id: str) -> None:
    ent = s.get(Entity, entity_id)
    cat, conf, reason = classify(s, entity_id)
    ent.category, ent.category_confidence, ent.category_reason = cat, conf, reason
