"""The drawing board: the design as something you arrange by hand (add, drag, connect, remove).

It edits the same design document as everything else (design.py), plus:

    networks: {"new:…": {"role", "name", "vlan"}}  networks you drew that don't exist yet
    planned:  {"new:…": {"name", "category", "status": "have"|"plan", "network"}}  things Scavenger can't see:
              already there (an unmanaged switch) or not bought yet
    links:    [[id, id] or [id, id, Mbit/s], ...]  cables you drew; recorded, never
              checked (nothing on the network proves a cable)
    ports:    {switch: {"count", "ports": {"1": id}}}  which port each cable is in; the cables themselves are links
    board:    {id: [x, y, network]}  where things are drawn; a device's position is inside its network's box

An unused position (its network changed since) is dropped, and the page finds the device a free spot.
"""

from __future__ import annotations

import re

from sqlalchemy.orm import Session

from .classify import CATEGORIES
from .design import ROLES, _resolve, guess_role

NEW = re.compile(r"^new:[a-z0-9-]{4,40}$")
INTERNET = "internet"


class Invalid(ValueError):
    """Something in a saved board doesn't add up."""


def _specs(s: Session, data: dict) -> dict[str, dict]:
    return {_resolve(s, k): v for k, v in data.get("devices", {}).items()}


def view(s: Session, graph: dict, details: list[dict], version: int, data: dict) -> dict:
    real = {n["scope"]: n for n in details}
    nodes = {n["id"]: n for n in graph["nodes"]}
    placed = data.get("board") or {}
    started = "board" in data

    def at(key: str, network: str | None = None) -> dict:
        p = placed.get(key)
        ok = p and p[2] == network
        return {"x": p[0] if ok else None, "y": p[1] if ok else None}

    nets = []
    for scope, spec in data.get("networks", {}).items():
        n = real.get(scope, {})
        new = scope.startswith("new:")
        nets.append({"id": scope, "new": new, "role": spec.get("role", "other"), "subnet": n.get("subnet"),
                     "speed_mbit": n.get("speed_mbit"),
                     "name": spec.get("name") if new else n.get("name") or n.get("subnet") or scope.rsplit(":", 1)[-1],
                     "vlan": spec.get("vlan") if new else n.get("vlan"), **at(scope)})
    missing_nets = [{"id": k, "new": False, "role": guess_role(n), "subnet": n["subnet"],
                     "speed_mbit": n.get("speed_mbit"), "vlan": n.get("vlan"),
                     "name": n.get("name") or n["subnet"], "x": None, "y": None}
                    for k, n in real.items() if k not in data.get("networks", {})]
    if not started:
        nets += missing_nets
        missing_nets = []
    boxes = {n["id"] for n in nets}

    def device(eid: str, network: str | None, spec: dict) -> dict:
        n = nodes.get(eid, {})
        network = network if network in boxes else None
        return {"id": eid, "new": False, "name": n.get("name") or spec.get("name") or "A device", "network": network,
                "category": n.get("category") or spec.get("category") or "unknown", "host": n.get("host"),
                "gateway": bool(n.get("gateway")), "presence": n.get("presence", "absent"), **at(eid, network)}

    items, designed = [], _specs(s, data)
    for eid, spec in designed.items():
        network = spec.get("network")
        if nodes.get(eid, {}).get("gateway"):  # drawn above its networks unless you put it in one
            network = placed[eid][2] if eid in placed else None
        items.append(device(eid, network, spec))
    for k, v in data.get("planned", {}).items():
        network = v.get("network") if v.get("network") in boxes else None
        items.append({"id": k, "new": True, "name": v["name"], "category": v["category"], "status": v["status"],
                      "network": network, "gateway": False, "presence": "present", **at(k, network)})
    spare = [device(n["id"], (n.get("networks") or [None])[0], {}) for n in graph["nodes"]
             if n["id"] not in designed and n["presence"] in ("present", "stale")
             and not (n["type"] == "guest" and not n.get("networks"))]

    ids = {i["id"] for i in items} | boxes | {INTERNET}
    links = data.get("links")
    if links is None:
        gateway = next((i["id"] for i in items if i["gateway"]), None)
        links = [[INTERNET, gateway]] if gateway else []
        links += [[gateway or INTERNET, b["id"]] for b in nets]
        links += [[sw, e] for sw, p in data.get("ports", {}).items() for e in p.get("ports", {}).values() if e]
    return {"version": version, "networks": nets, "items": items, "internet": at(INTERNET),
            "links": _links(_resolved(s, links), ids),
            "ports": _ports(s, data), "spare": spare, "spare_networks": missing_nets}


def _links(links: list, ids: set[str]) -> list[list[str]]:
    seen: dict[frozenset, list[str]] = {}
    for a, b, *speed in links:
        if a != b and a in ids and b in ids:
            seen.setdefault(frozenset((a, b)), [a, b, *speed])
    return list(seen.values())


def _resolved(s: Session, links: list) -> list:
    return [[_resolve(s, a), _resolve(s, b), *speed] for a, b, *speed in links]


def _ports(s: Session, data: dict) -> dict:
    return {_resolve(s, k): {"count": v["count"], "ports": {p: _resolve(s, e) for p, e in v["ports"].items() if e}}
            for k, v in data.get("ports", {}).items()}


def plug(s: Session, data: dict, graph: dict, details: list[dict], switch: str, count: int, ports: dict,
         speeds: dict | None) -> None:
    """Say what's in each port of a switch. Replaces its cables, except to things only planned."""
    planned = data.get("planned", {})
    here = {n["id"] for n in graph["nodes"]} | {k for k, v in planned.items() if v["status"] == "have"}
    if switch not in here:
        raise Invalid("No such switch.")
    clean: dict[str, str] = {}
    for p, e in ports.items():
        if p.isdigit() and 1 <= int(p) <= count and e in here and e != switch and e not in clean.values():
            clean[str(int(p))] = e
    links = data.get("links")
    if links is None:  # before the board was first saved: start from the lines it would have drawn
        links = view(s, graph, details, 0, data)["links"]
    before, kept = {}, []
    for a, b, *speed in _resolved(s, links):
        other = b if a == switch else a if b == switch else None
        if other in here:
            before[other] = speed
        else:
            kept.append([a, b, *speed])
    for p, e in clean.items():
        speed = before.get(e, []) if speeds is None else [speeds[p]] if speeds.get(p) else []
        kept.append([switch, e, *speed])
    data["links"] = kept
    data.setdefault("ports", {})[switch] = {"count": count, "ports": clean}


def drawn(s: Session, graph: dict, details: list[dict], data: dict) -> dict:
    """What you drew that belongs on the map of today: things you have, and the cables between them."""
    real = {n["scope"] for n in details}
    items = [{"id": k, "name": v["name"], "category": v["category"], "drawn": True, "presence": "present",
              "network": v["network"] if v.get("network") in real else None}
             for k, v in data.get("planned", {}).items() if v["status"] == "have"]
    ports = _ports(s, data)
    links = data.get("links")
    if links is None:
        links = [[sw, e] for sw, p in ports.items() for e in p["ports"].values()]
    ids = {n["id"] for n in graph["nodes"]} | {i["id"] for i in items} | real | {INTERNET}
    return {"items": items, "links": _links(_resolved(s, links), ids), "ports": ports}


def apply(s: Session, data: dict, graph: dict, details: list[dict], body: dict) -> None:
    """Replace what's drawn in `data` with the saved board."""
    nodes = {n["id"]: n for n in graph["nodes"]}
    before, old_nets = _specs(s, data), data.get("networks", {})
    known_nets = {n["scope"] for n in details} | set(old_nets)
    nets, devices, planned, board = {}, {}, {}, {}

    for n in body["networks"]:
        if n["role"] not in ROLES:
            raise Invalid("Unknown network role.")
        spec = {"role": n["role"]}
        if NEW.match(n["id"]):
            spec |= {"name": n["name"].strip() or "New network", "vlan": n["vlan"]}
        elif n["id"] not in known_nets or n["id"].startswith("new:"):
            raise Invalid("A network on the board doesn't exist.")
        nets[n["id"]] = spec
        board[n["id"]] = [n["x"], n["y"], None]

    for i in body["items"]:
        eid, network = i["id"], i["network"]
        if network is not None and network not in nets:
            raise Invalid("A device is on a network that isn't on the board.")
        if NEW.match(eid):
            if i["category"] not in CATEGORIES:
                raise Invalid("Unknown kind of device.")
            planned[eid] = {"name": i["name"].strip() or "New device", "category": i["category"],
                            "status": i["status"], "network": network}
        elif eid in nodes or eid in before:
            n = nodes.get(eid, {})
            spec = dict(before.get(eid) or {"expect": "present", "name": n.get("name"), "category": n.get("category")})
            if not (n.get("gateway") and network is None):
                spec["network"] = network
            devices[eid] = spec
        else:
            raise Invalid("A device on the board doesn't exist.")
        board[eid] = [i["x"], i["y"], network]
    if set(nets) & (set(planned) | set(devices)):
        raise Invalid("Two things on the board share an id.")
    board[INTERNET] = [body["internet"]["x"], body["internet"]["y"], None]

    # What you just changed by hand is worth hearing about again, even if you ignored it before.
    moved = {f"misplaced:{e}" for e, v in devices.items()
             if e in before and v.get("network") != before[e].get("network")}
    again = moved | {f"unexpected:{e}" for e in before if e not in devices}
    again |= {f"network:{k}" for k in old_nets if k not in nets}
    data["ignored"] = [k for k in data.get("ignored", []) if k not in again]
    switches = {k: {"count": v["count"], "ports": {p: e for p, e in v["ports"].items() if e in board}}
                for k, v in body["ports"].items() if k in board}
    data.update(ports=switches, networks=nets, devices=devices, planned=planned, board=board,
                links=_links(body["links"], set(board)))


def match(new: dict, details: list[dict], designed: dict) -> dict | None:
    """The real network that turns out to be one you drew: same VLAN, and not in the design yet."""
    return next((n for n in details if new.get("vlan") and n.get("vlan") is not None
                 and str(n["vlan"]) == str(new["vlan"]) and n["scope"] not in designed), None)


def built(data: dict, new_id: str, scope: str) -> None:
    """A network you drew now exists: it becomes the real one everywhere in the design."""
    nets = data["networks"]
    nets[scope] = {"role": nets.pop(new_id).get("role", "other")}
    for spec in [*data.get("devices", {}).values(), *data.get("planned", {}).values()]:
        if spec.get("network") == new_id:
            spec["network"] = scope
    board = data.get("board", {})
    if new_id in board:
        board[scope] = board.pop(new_id)
    for p in board.values():
        if p[2] == new_id:
            p[2] = scope
    data["links"] = [[scope if e == new_id else e for e in pair] for pair in data.get("links") or []]
