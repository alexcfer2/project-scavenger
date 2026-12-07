"""The apps (containers) on each machine, as last reported by Docker."""

from __future__ import annotations

from sqlalchemy.orm import Session

from ..integrations import docker
from .identity import _canonical


def view(s: Session, graph: dict) -> dict[str, dict]:
    live = {n["id"] for n in graph["nodes"]}
    out = {}
    for r in docker.rows(s):
        eid = _canonical(s, r.state["entity"])
        if eid in live:
            out[eid] = {"id": r.kind.split(":", 1)[1], "apps": r.state.get("apps", []), "error": r.error,
                        "version": r.state.get("version"), "port": r.state["port"], "checked_at": r.checked_at}
    return out


def name_doors(public: dict | None, apps: dict[str, dict]) -> None:
    """A public address that leads to a machine's port leads to the app behind that port."""
    for d in (public or {}).get("doors", []):
        target = apps.get((d.get("target") or {}).get("id"), {"apps": []})
        d["app"] = next((a["name"] for a in target["apps"] for p in a["ports"]
                         if p["proto"] == "tcp" and d.get("port") and str(p["port"]) == str(d["port"])), None)
