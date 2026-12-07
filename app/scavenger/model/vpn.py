"""WireGuard on the map: each server's devices, on the internet side. A view, not part of the inventory."""

from __future__ import annotations

from datetime import datetime, timedelta

from sqlalchemy.orm import Session

from ..integrations import wireguard
from .identity import _canonical
from .store import now

UNUSED = timedelta(days=90)


def view(s: Session, graph: dict) -> list[dict]:
    nodes = {n["id"]: n for n in graph["nodes"]}
    out = []
    for r in wireguard.rows(s):
        eid, hid = _canonical(s, r.state["entity"]), r.kind.split(":", 1)[1]
        said = r.state.get("said", {})
        peers = []
        for p in r.state.get("peers", []):
            mine = said.get(p["id"], {})
            home = _canonical(s, mine["home"]) if mine.get("home") else None
            seen = datetime.fromisoformat(p["seen"]) if p["seen"] else None
            online = bool(seen and r.checked_at and r.checked_at - seen < wireguard.ONLINE)
            peers.append({"id": f"wg:{hid}:{p['id']}",
                          "name": mine.get("name") or p["name"] or p["address"] or "Unnamed",
                          "address": p["address"], "routes": p["routes"], "last_seen": p["seen"], "online": online,
                          "home": {"id": home, "name": nodes[home]["name"]} if home in nodes else None})
        peers.sort(key=lambda p: (not p["online"], p["name"].lower()))
        out.append({"id": hid, "machine": {"id": eid, "name": nodes[eid]["name"]} if eid in nodes else None,
                    "source": r.state["source"], "peers": peers, "error": r.error, "checked_at": r.checked_at})
    return out


def unused(view_: list[dict], at: datetime | None = None) -> list[dict]:
    """Devices that could connect but haven't for months: keys worth taking back."""
    at = at or now()
    return [p for v in view_ if not v["error"] for p in v["peers"]
            if not p["last_seen"] or at - datetime.fromisoformat(p["last_seen"]) > UNUSED]
