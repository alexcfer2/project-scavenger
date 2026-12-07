"""What each NAS last reported about itself."""

from __future__ import annotations

from sqlalchemy.orm import Session

from ..integrations import nas
from .identity import _canonical

FULL = 90


def view(s: Session, graph: dict) -> dict[str, dict]:
    live = {n["id"] for n in graph["nodes"]}
    out = {}
    for r in nas.rows(s):
        eid = _canonical(s, r.state["entity"])
        if eid in live:
            out[eid] = {**r.state.get("report", {}), "id": r.kind.split(":", 1)[1], "error": r.error,
                        "checked_at": r.checked_at}
    return out


def problems(v: dict) -> list[tuple[str, str, str]]:
    """(level, what, why) for one NAS."""
    out = []
    bad = [p["name"] for p in v.get("pools", []) if p["state"] in ("degraded", "crashed")]
    if bad:
        out.append(("action", f"has a storage problem ({', '.join(bad[:2])})",
                    "A disk may have failed. Your files could be at risk: check it, and your backups, now."))
    failing = [d["name"] for d in v.get("disks", []) if d["state"] == "failing"]
    if failing:
        out.append(("action", f"says {failing[0]} is failing", "Replace it soon, and check your backups."))
    if v.get("failed") and not out:
        out.append(("action", "says its system has failed", "Open its own page to see what's wrong."))
    full = [x for x in v.get("volumes", []) if x["used"] >= FULL]
    if full:
        out.append(("worth_a_look", f"is {full[0]['used']}% full", "It can slow down or stop saving files when full."))
    return out
