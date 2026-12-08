"""The target design and the differences from reality (MODEL.md §5, CONCEPT.md: "Design how you want it").

A design is a versioned JSON document: every change saves a new version, so history is kept.

    networks: {scope: {"role": "servers"|"main"|"iot"|"guest"|"management"|"other"}}
    rules:    {rule_id: true|false}
    devices:  {entity_id: {"expect": "present"|"offline_ok", "network": scope|None, "name", "category"}}
    public:   {door_id: {"label", "protection"}}  (absent until Cloudflare is connected)
    planned, links, board: what you drew by hand (board.py)
    ports:    {switch_entity_id: {"count": n, "ports": {"1": entity_id, ...}}}
    ignored:  [finding keys]

Findings are computed on demand from the current map; "missing" is only claimed when the network the device
belongs on was successfully checked (coverage), otherwise it is "can't confirm".
"""

from __future__ import annotations

import json
from dataclasses import asdict, dataclass, field
from datetime import datetime
from typing import Any

from sqlalchemy import JSON, Boolean, Integer, select
from sqlalchemy.orm import Mapped, Session, mapped_column

from .identity import _canonical
from .store import Base, Fact, UTCDateTime, now

ROLES = ("main", "servers", "iot", "guest", "management", "other")
SMART = {"camera", "iot_other", "smart_plug_switch", "sensor_hub", "tv_media", "speaker_assistant"}
INFRA = {"server", "nas", "hypervisor", "computer"}
ADMIN = {"router", "nas", "hypervisor", "firewall", "switch", "access_point", "printer"}

RULES = {
    "cameras-own-network": ("Cameras live on their own network",
                            "Cameras never share a network with servers or computers."),
    "smart-off-servers": ("Smart devices stay off the servers network",
                          "Smart-home and media devices aren't on a network you marked as servers."),
    "no-legacy": ("No Telnet or FTP", "No device accepts Telnet or FTP, which send passwords unencrypted."),
    "admin-https": ("Admin pages use HTTPS", "Routers, NAS and other admin pages don't rely on plain HTTP."),
}


class Design(Base):
    __tablename__ = "designs"
    version: Mapped[int] = mapped_column(Integer, primary_key=True)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime(), default=now)
    data: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)
    note: Mapped[str] = mapped_column(default="")
    current: Mapped[bool] = mapped_column(Boolean, default=True)


@dataclass
class Finding:
    key: str
    state: str  # missing | unexpected | misplaced | rule | unknown | plan
    title: str
    explanation: str
    entities: list[str] = field(default_factory=list)
    actions: list[str] = field(default_factory=list)  # add | remove | update | done | ignore


def current(s: Session) -> Design | None:
    return s.scalars(select(Design).where(Design.current.is_(True)).order_by(Design.version.desc())).first()


def save(s: Session, data: dict, note: str) -> Design:
    for d in s.scalars(select(Design).where(Design.current.is_(True))).all():
        d.current = False
    last = s.scalars(select(Design.version).order_by(Design.version.desc())).first() or 0
    d = Design(version=last + 1, data=json.loads(json.dumps(data)), note=note[:200], current=True)
    s.add(d)
    s.flush()
    return d


def adopt(s: Session, graph: dict, summary: dict) -> Design:
    """Start from what exists today: every device on the map, where it is now, and the recommended rules."""
    devices = {}
    for n in graph["nodes"]:
        if n["presence"] in ("absent",) or (n["type"] == "guest" and not n.get("networks")):
            continue
        devices[n["id"]] = {"expect": "present", "network": (n.get("networks") or [None])[0], "name": n["name"],
                            "category": n["category"]}
    networks = {d["scope"]: {"role": guess_role(d)} for d in summary.get("network_details", [])}
    data = {"networks": networks, "rules": {r: True for r in RULES}, "devices": devices, "ports": {},
            "ignored": []}
    doors = _doors(s, graph)
    if doors is not None:
        data["public"] = {d["id"]: public_spec(d) for d in doors}
    return save(s, data, "Started from the current network")


def _doors(s: Session, graph: dict) -> list[dict] | None:
    from . import public
    v = public.view(s, graph)
    return None if v is None else v["doors"]


def public_spec(d: dict) -> dict:
    return {"label": d["label"], "protection": d["protection"]}


def _public_findings(s: Session, graph: dict, meant: dict | None) -> list[Finding]:
    doors = _doors(s, graph)
    if doors is None:
        return []
    if meant is None:  # the design predates Cloudflare: one question, not one per address
        return [Finding("public-all:", "unexpected", "Your public addresses aren't in your design yet",
                        f"{len(doors)} found: " + ", ".join(d["label"] for d in doors[:4]) + ("…" if len(doors) > 4
                                                                                               else "."),
                        sorted({d["target"]["id"] for d in doors if d["target"]}), ["add", "ignore"])] if doors else []
    out = []
    for d in doors:
        where = [d["target"]["id"]] if d["target"] else []
        spec = meant.get(d["id"])
        if spec is None:
            out.append(Finding(f"public:{d['id']}", "unexpected", f"{d['label']} is now public",
                               "It can be reached from the internet, and your design doesn't include it.", where,
                               ["add", "ignore"]))
        elif spec.get("protection") == "login" and d["protection"] in ("open", "partly"):
            out.append(Finding(f"unprotected:{d['id']}", "rule", f"{d['label']} no longer always asks for a login",
                               "Your design has it behind a Cloudflare login.", where, ["update", "ignore"]))
    here = {d["id"] for d in doors}
    out += [Finding(f"nopublic:{k}", "missing", f"{v.get('label')} is no longer public",
                    "Your design says it can be reached from the internet.", [], ["remove", "ignore"])
            for k, v in meant.items() if k not in here]
    return out


def guess_role(net: dict) -> str:
    name = str(net.get("name") or "").lower()
    for word, role in (("iot", "iot"), ("guest", "guest"), ("mgmt", "management"), ("manage", "management"),
                       ("server", "servers"), ("lab", "servers")):
        if word in name:
            return role
    return "other"


def _resolve(s: Session, entity_id: str) -> str:
    return _canonical(s, entity_id)


def findings(s: Session, graph: dict, design: Design) -> list[dict]:
    data = design.data or {}
    nodes = {n["id"]: n for n in graph["nodes"]}
    roles = {scope: v.get("role", "other") for scope, v in data.get("networks", {}).items()}
    names = {scope: scope.rsplit(":", 1)[-1] for scope in roles}
    for d in graph.get("network_names", []):
        names[d["scope"]] = d["name"] or names.get(d["scope"], d["scope"])
    names |= {k: v["name"] for k, v in data.get("networks", {}).items() if k.startswith("new:")}
    ignored = set(data.get("ignored", []))
    out: list[Finding] = []
    designed = {}
    for eid, spec in data.get("devices", {}).items():
        designed[_resolve(s, eid)] = spec

    from . import health
    quiet = health.quiet(s, graph)

    # Devices in the design
    for eid, spec in designed.items():
        n = nodes.get(eid)
        label = spec.get("name") or (n or {}).get("name") or "A device"
        if spec.get("expect") == "offline_ok":
            continue
        if n is None or n["presence"] == "absent":
            out.append(Finding(f"missing:{eid}", "missing", f"{label} is missing",
                               "It's in your design but hasn't answered in the last few successful scans.",
                               [eid] if n else [], ["remove", "ignore"]))
        elif eid in quiet:
            out.append(Finding(f"missing:{eid}", "missing", f"{label} is missing",
                               "It's in your design but stopped answering pings.", [eid], ["remove", "ignore"]))
        elif n["presence"] in ("unknown", "stale"):
            out.append(Finding(f"unknown:{eid}", "unknown", f"Can't confirm {label}",
                               "Scavenger hasn't been able to check the network it belongs on recently.", [eid],
                               ["ignore"]))
        elif spec.get("network") and n.get("networks") and spec["network"] not in n["networks"]:
            now_on = names.get(n["networks"][0], n["networks"][0].rsplit(":", 1)[-1])
            want = names.get(spec["network"], spec["network"].rsplit(":", 1)[-1])
            out.append(Finding(f"misplaced:{eid}", "misplaced", f"{label} is on {now_on}",
                               f"Your design has it on {want}.", [eid], ["update", "ignore"]))

    # Devices not in the design
    for eid, n in nodes.items():
        if eid in designed or n["presence"] not in ("present", "stale"):
            continue
        if n["type"] == "guest" and not n.get("networks"):
            continue
        out.append(Finding(f"unexpected:{eid}", "unexpected", f"{n['name']} isn't in your design",
                           "A device Scavenger found that your design doesn't include.", [eid], ["add", "ignore"]))

    out += _board_findings(graph, data)
    out += _public_findings(s, graph, data.get("public"))
    out += _rule_findings(s, nodes, data.get("rules", {}), roles)
    return [asdict(f) for f in out if f.key not in ignored]


def _board_findings(graph: dict, data: dict) -> list[Finding]:
    from .board import match
    if "board" not in data:
        return []
    out, taken = [], set()
    nets, details = data.get("networks", {}), graph.get("network_names", [])
    for k, v in nets.items():
        if not k.startswith("new:"):
            continue
        real = match(v, details, nets)
        vlan = f"VLAN {v['vlan']}. " if v.get("vlan") else ""
        if real:
            taken.add(real["scope"])
            out.append(Finding(f"build:{k}", "plan", f"{v['name']} exists now",
                               f"{vlan}Scavenger found it on your network.", [], ["done", "ignore"]))
        else:
            out.append(Finding(f"build:{k}", "plan", f"Create the network {v['name']}",
                               f"{vlan}It's in your design but Scavenger can't see it yet.", [], ["ignore"]))
    out += [Finding(f"network:{n['scope']}", "unexpected",
                    f"The network {n['name'] or n['subnet']} isn't in your design",
                    "A network Scavenger found that your design doesn't include.", [], ["add", "ignore"])
            for n in details if n["scope"] not in nets and n["scope"] not in taken]
    out += [Finding(f"todo:{k}", "plan", f"Add {v['name']}", "You plan to add it.", [], ["done", "ignore"])
            for k, v in data.get("planned", {}).items() if v["status"] == "plan"]
    return out


def _ports(s: Session) -> dict[str, set[int]]:
    found: dict[str, set[int]] = {}
    for f in s.scalars(select(Fact).where(Fact.kind == "port_open", Fact.open.is_(True))).all():
        if str(f.value.get("port", "")).isdigit():
            found.setdefault(f.entity_id, set()).add(int(f.value["port"]))
    return found


def _rule_findings(s: Session, nodes: dict, rules: dict, roles: dict) -> list[Finding]:
    out: list[Finding] = []
    live = {e: n for e, n in nodes.items() if n["presence"] in ("present", "stale")}
    by_net: dict[str, list[str]] = {}
    for e, n in live.items():
        for scope in n.get("networks", []):
            by_net.setdefault(scope, []).append(e)
    ports = _ports(s)

    if rules.get("cameras-own-network"):
        bad = sorted({e for members in by_net.values() for e in members if live[e]["category"] == "camera"
                      and any(live[o]["category"] in INFRA for o in members)})
        if bad:
            out.append(Finding("rule:cameras-own-network", "rule", RULES["cameras-own-network"][0] + ": not yet",
                               f"{len(bad)} camera(s) share a network with servers or computers.", bad, ["ignore"]))
    if rules.get("smart-off-servers"):
        servers = {scope for scope, role in roles.items() if role == "servers"}
        bad = sorted({e for scope in servers for e in by_net.get(scope, []) if live[e]["category"] in SMART})
        if bad:
            out.append(Finding("rule:smart-off-servers", "rule", RULES["smart-off-servers"][0] + ": not yet",
                               f"{len(bad)} smart device(s) are on a network you marked as servers.", bad, ["ignore"]))
        elif not servers:
            out.append(Finding("rule:smart-off-servers", "unknown", "Which network is for servers?",
                               "Mark a network as 'servers' in your design so this rule can be checked.", [],
                               ["ignore"]))
    if rules.get("no-legacy"):
        bad = sorted(e for e in live if ports.get(e, set()) & {21, 23})
        if bad:
            out.append(Finding("rule:no-legacy", "rule", RULES["no-legacy"][0] + ": not yet",
                               f"{len(bad)} device(s) accepted Telnet or FTP when last checked.", bad, ["ignore"]))
    if rules.get("admin-https"):
        bad = []
        for e, n in live.items():
            if n["category"] not in ADMIN or 80 not in ports.get(e, set()):
                continue
            pages = s.scalars(select(Fact).where(Fact.entity_id == e, Fact.kind == "http_info",
                                                 Fact.open.is_(True))).all()
            secure = any(str(p.value.get("url", "")).startswith("https://") or
                         str(p.value.get("redirect", "")).startswith("https://") for p in pages)
            if not secure and not (ports.get(e, set()) & {443, 8443, 5001, 9443}):
                bad.append(e)
        if bad:
            out.append(Finding("rule:admin-https", "rule", RULES["admin-https"][0] + ": not yet",
                               f"{len(bad)} admin page(s) only use plain HTTP.", bad, ["ignore"]))
    return out
