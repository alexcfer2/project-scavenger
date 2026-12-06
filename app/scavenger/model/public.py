"""What is reachable from the internet: the public addresses of Cloudflare Tunnels, matched to home devices.

Cloudflare doesn't say which machine runs a tunnel, and "localhost" in a tunnel means that machine, so the user
says which one it is (or that it's elsewhere). Where an address leads can be corrected too. A view over the last
sync; nothing is probed.
"""

from __future__ import annotations

import ipaddress

from sqlalchemy.orm import Session

from .identity import _canonical
from .remote import _homes, _norm, reachable
from .store import Integration

SENSITIVE = {"router", "firewall", "switch", "access_point", "hypervisor", "nas", "camera"}


def _local(host: str) -> bool:
    if host in ("localhost", "host.docker.internal"):
        return True
    try:
        return ipaddress.ip_address(host).is_loopback
    except ValueError:
        return False


def _guess(homes: dict, host: str, machine: str | None) -> str | None:
    if _local(host):
        return machine
    try:
        ipaddress.ip_address(host)
        hits = [e for e, h in homes.items() if host in h["ips"]]
    except ValueError:
        hits = [e for e, h in homes.items() if _norm(host) and _norm(host) in h["names"]]
        if not hits and "." not in host:
            return machine  # a bare name nothing at home has: a container next to the tunnel
    return hits[0] if len(hits) == 1 else None


def machine_slots(state: dict, t: dict) -> list[str | None]:
    """One entry per machine running the tunnel: a device id, "" (not at home), or None (not said yet)."""
    saved = state.get("machines", {}).get(t["id"], [])
    saved = [saved] if isinstance(saved, str) else list(saved)
    return saved + [None] * (max(1, t.get("copies", 1)) - len(saved))


def label(d: dict) -> str:
    return d["hostname"] + (f" ({d['path']})" if d["path"] else "")


def view(s: Session, graph: dict, networks: list[dict] = ()) -> dict | None:
    row = s.get(Integration, "cloudflare")
    if row is None:
        return None
    state = row.state or {}
    nodes = {n["id"]: n for n in graph["nodes"]}
    homes = _homes(s, graph)

    def chosen(value: str | None) -> tuple[bool, str | None]:
        """(the user has said, what they said; None = not at home)"""
        if value is None:
            return False, None
        if not value:
            return True, None
        eid = _canonical(s, value)
        return (True, eid) if eid in nodes else (False, None)

    def ref(eid: str | None) -> dict | None:
        return {"id": eid, "name": nodes[eid]["name"], "presence": nodes[eid]["presence"],
                "category": nodes[eid]["category"]} if eid else None

    out: dict = {"tunnels": [], "doors": [], "public": {}, "error": row.error, "synced_at": state.get("synced_at"),
                 "needs_dns": bool(state.get("needs_dns")), "knows_logins": state.get("knows_logins", True)}
    for t in state.get("tunnels", []):
        slots = [chosen(x) for x in machine_slots(state, t)]
        said = all(a for a, _ in slots)
        at_home = list(dict.fromkeys(e for _, e in slots if e))
        # "localhost" in a tunnel that runs on several machines could be any of them: don't guess
        machine = at_home[0] if len(slots) == 1 and at_home else None
        out["tunnels"].append({"id": t["id"], "name": t["name"], "status": t["status"], "in_file": t["in_file"],
                               "machines": [ref(e) for e in at_home], "answered": said,
                               "slots": [{"answered": a, "id": e} for a, e in slots], "doors": len(t["doors"]),
                               "networks": reachable(t.get("networks", []), list(networks))})
        for d in t["doors"]:
            corrected, eid = chosen(state.get("leads_to", {}).get(d["id"]))
            if not corrected:
                eid = _guess(homes, d["host"], machine) if d["host"] else None
            out["doors"].append({**d, "label": label(d), "tunnel": t["name"], "tunnel_id": t["id"],
                                 "status": t["status"], "target": ref(eid), "corrected": corrected,
                                 "elsewhere": said and not at_home and not eid})
            if eid:
                out["public"].setdefault(eid, []).append(d["id"])
    out["doors"].sort(key=lambda d: d["label"])
    return out
