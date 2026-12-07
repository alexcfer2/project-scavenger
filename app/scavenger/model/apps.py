"""The apps (containers) on each machine, as last reported by Docker."""

from __future__ import annotations

import re

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..integrations import docker
from .identity import _canonical
from .store import Fact

# Apps that hold the keys to everything else, by image name or by what their web page calls itself.
PASSWORDS = [(r"vaultwarden", "Vaultwarden"), (r"bitwarden", "Bitwarden"), (r"passbolt", "Passbolt"),
             (r"psono", "Psono")]
CONTROL = [(r"portainer", "Portainer"), (r"\bdockge\b", "Dockge"), (r"phpmyadmin", "phpMyAdmin"),
           (r"adminer", "Adminer"), (r"pgadmin", "pgAdmin"),
           (r"code-server", "code-server"), (r"\bcockpit\b", "Cockpit"),
           (r"webmin", "Webmin"),
           (r"wg-easy", "wg-easy")]


def view(s: Session, graph: dict) -> dict[str, dict]:
    live = {n["id"] for n in graph["nodes"]}
    out = {}
    for r in docker.rows(s):
        eid = _canonical(s, r.state["entity"])
        if eid in live:
            out[eid] = {"id": r.kind.split(":", 1)[1], "apps": r.state.get("apps", []), "error": r.error,
                        "version": r.state.get("version"), "port": r.state["port"], "checked_at": r.checked_at}
    return out


def wireguard(apps: dict[str, dict]) -> bool:
    return any(re.search(r"wg-easy|wireguard", a["image"]) for v in apps.values() for a in v["apps"]
               if a["name"] != "scavenger-wireguard")


def powerful(s: Session, d: dict, apps: dict[str, dict]) -> tuple[str, str] | None:
    """("passwords" | "control", its name) when a public address leads to an app that guards everything else."""
    eid = (d.get("target") or {}).get("id")
    port = str(d.get("port") or "")
    if not eid or not port:
        return None
    known = [a["image"].lower() for a in apps.get(eid, {"apps": []})["apps"] for p in a["ports"]
             if p["proto"] == "tcp" and str(p["port"]) == port]
    known += [str(f.value.get("title", "")).lower() for f in s.scalars(select(Fact).where(
        Fact.entity_id == eid, Fact.kind == "http_info", Fact.open.is_(True))) if str(f.value.get("port")) == port]
    for kind, names in (("passwords", PASSWORDS), ("control", CONTROL)):
        for pattern, name in names:
            if any(re.search(pattern, k) for k in known):
                return kind, name
    return None


def name_doors(public: dict | None, apps: dict[str, dict]) -> None:
    """A public address that leads to a machine's port leads to the app behind that port."""
    for d in (public or {}).get("doors", []):
        target = apps.get((d.get("target") or {}).get("id"), {"apps": []})
        d["app"] = next((a["name"] for a in target["apps"] for p in a["ports"]
                         if p["proto"] == "tcp" and d.get("port") and str(p["port"]) == str(d["port"])), None)
