"""Remote access: where Tailscale devices belong on the map.

A device that is both at home and on Tailscale must appear once. It is linked automatically only when its
private address AND its name both agree with one home device: an address alone isn't enough, because a laptop
in a hotel can have the same private address as something at home. Otherwise the user is asked.

This is a view over the last sync: remote devices are not part of the inventory or the design.
"""

from __future__ import annotations

import ipaddress
import re
from datetime import datetime, timedelta

from sqlalchemy import select
from sqlalchemy.orm import Session

from .identity import _canonical
from .store import Fact, IdentifierRow, Integration, now

AWAY_AFTER = timedelta(hours=2)
EXPIRY_WARNING = timedelta(days=14)
FORGOTTEN = timedelta(days=30)


def _norm(name: str) -> str:
    n = re.sub(r"[^a-z0-9]", "", name.split(".")[0].lower())
    return n if len(n) >= 3 else ""


def category(d: dict) -> str:
    os, name = d.get("os", "").lower(), d.get("name", "").lower()
    if "ipad" in name or "tablet" in name:
        return "tablet"
    return {"ios": "phone", "android": "phone", "macos": "computer", "windows": "computer", "tvos": "tv_media",
            "linux": "server", "freebsd": "server"}.get(os, "unknown")


def _homes(s: Session, graph: dict) -> dict[str, dict]:
    homes = {n["id"]: {"ips": set(), "names": {_norm(n["name"])} - {""}, "seen": None} for n in graph["nodes"]}
    for r in s.scalars(select(IdentifierRow).where(IdentifierRow.active.is_(True),
                                                   IdentifierRow.type.in_(["ipv4", "hostname"]))).all():
        if h := homes.get(r.entity_id):
            if r.type == "ipv4":
                h["ips"].add(r.value)
            elif _norm(r.value):
                h["names"].add(_norm(r.value))
    for f in s.scalars(select(Fact).where(Fact.kind.in_(["name", "host_seen"]), Fact.open.is_(True))).all():
        if h := homes.get(f.entity_id):
            if f.kind == "name" and _norm(str(f.value.get("name", ""))):
                h["names"].add(_norm(str(f.value["name"])))
            elif f.kind == "host_seen":
                h["seen"] = max(h["seen"], f.last_seen) if h["seen"] else f.last_seen
    return homes


def match(s: Session, d: dict, homes: dict[str, dict], links: dict[str, str]) -> tuple[str | None, list[str]]:
    """(the home device this is, home devices it might be). The user's answer always wins."""
    if d["id"] in links:
        answer = links[d["id"]]
        if not answer:
            return None, []
        if (eid := _canonical(s, answer)) in homes:
            return eid, []
    if d.get("external"):
        return None, []
    ips, names = set(d.get("home_addresses", [])), {_norm(d["name"]), _norm(d.get("hostname", ""))} - {""}
    by_ip = {e for e, h in homes.items() if h["ips"] & ips}
    by_name = {e for e, h in homes.items() if h["names"] & names}
    both = by_ip & by_name
    if len(both) == 1:
        return next(iter(both)), []
    return None, sorted(by_ip | by_name)[:4]


def reachable(routes: list[str], networks: list[dict]) -> list[str]:
    """Names of home networks these Tailscale routes lead to (the 'everything' exit-node route doesn't count)."""
    out = []
    for n in networks:
        for r in routes:
            try:
                route, home = ipaddress.ip_network(r, strict=False), ipaddress.ip_network(n["subnet"])
            except ValueError:
                continue
            if route.version == 4 and route.prefixlen > 0 and route.overlaps(home):
                out.append(n.get("name") or n["subnet"])
                break
    return out


def view(s: Session, graph: dict, networks: list[dict], at: datetime | None = None) -> dict | None:
    row = s.get(Integration, "tailscale")
    if row is None:
        return None
    at = at or now()
    state = row.state or {}
    links, homes = state.get("links", {}), _homes(s, graph)
    nodes = {n["id"]: n for n in graph["nodes"]}
    out: dict = {"devices": [], "at_home": {}, "away": [], "via": None, "reach": [], "error": row.error,
                 "synced_at": state.get("synced_at")}
    for d in sorted(state.get("devices", []), key=lambda d: (not d["online"], d["name"].lower())):
        eid, maybe = match(s, d, homes, links)
        info = {k: d.get(k) for k in ("name", "os", "address", "online", "last_seen", "external", "expires")}
        info |= {"id": f"ts:{d['id']}", "category": category(d), "answered": d["id"] in links, "home": None,
                 "maybe": [{"id": e, "name": nodes[e]["name"]} for e in maybe]}
        away = False
        if eid:
            h = homes[eid]
            info["category"] = nodes[eid]["category"] if nodes[eid]["category"] != "unknown" else info["category"]
            elsewhere = d["online"] and d.get("home_addresses") and not (set(d["home_addresses"]) & h["ips"])
            away = nodes[eid]["presence"] == "absent" or bool(
                elsewhere and (h["seen"] is None or at - h["seen"] > AWAY_AFTER))
            info["home"] = {"id": eid, "name": nodes[eid]["name"]}
        if eid and not away:
            out["at_home"].setdefault(eid, info)  # online ones sort first
        else:
            out["devices"].append(info)
            if eid:
                out["away"].append(eid)
        nets = reachable(d.get("routes", []), networks)
        if nets:
            out["reach"].append({"name": nodes[eid]["name"] if eid else d["name"], "networks": nets})
            if eid and not away and out["via"] is None:
                out["via"] = eid
    return out


def expiring(view_: dict | None, at: datetime | None = None) -> list[tuple[str, int]]:
    """(name, days left) of devices whose Tailscale login runs out soon, leaving out long-forgotten ones."""
    from ..integrations.tailscale import parse_time
    at, out = at or now(), []
    for d in [*view_["devices"], *view_["at_home"].values()] if view_ else []:
        expires, seen = parse_time(d["expires"]), parse_time(d["last_seen"])
        if d["external"] or expires is None or expires - at > EXPIRY_WARNING:
            continue
        if d["online"] or (seen and at - seen < FORGOTTEN):
            out.append((d["name"], max(0, (expires - at).days)))
    return sorted(out, key=lambda x: x[1])
