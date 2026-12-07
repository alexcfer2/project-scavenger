"""Docker, read-only: which apps run on a machine.

Docker's own socket can't be shared safely: whoever can use it controls the machine, and app details contain
passwords. So Scavenger talks only to a small helper (wollomatic/socket-proxy) on the Docker machine, set to answer
two questions, the version and the list of running apps, and only to Scavenger's address. A helper (or a Docker)
that answers more than that is refused, with a warning. Of the list, only names, images and ports are kept.
"""

from __future__ import annotations

import ipaddress
import json
import logging
import secrets
import socket

import httpx
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..model.engine import Engine
from ..model.identity import _canonical
from ..model.observations import clean_text
from ..model.store import Fact, Integration, now

log = logging.getLogger("scavenger.docker")
PORT = 2375
IMAGE = "wollomatic/socket-proxy:1.14.0"
MAX_BYTES, MAX_APPS = 5_000_000, 500
HOME = [ipaddress.ip_network(n) for n in ("10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16")]


class DockerError(RuntimeError):
    pass


def new_kind() -> str:
    return f"docker:{secrets.token_hex(6)}"


def address(s: Session, entity_id: str) -> str | None:
    """Where a device is now: its most recently seen home address."""
    for f in s.scalars(select(Fact).where(Fact.entity_id == entity_id, Fact.kind == "address", Fact.open.is_(True))
                       .order_by(Fact.last_seen.desc())).all():
        try:
            ip = ipaddress.IPv4Address(str(f.value.get("address")))
        except ValueError:
            continue
        if any(ip in n for n in HOME):
            return str(ip)
    return None


def own_address(ip: str) -> str | None:
    """The address this Scavenger uses to reach `ip`. Nothing is sent."""
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as k:
        try:
            k.connect((ip, 9))
            return k.getsockname()[0]
        except OSError:
            return None


def command(me: str, port: int = PORT) -> str:
    """What to run on the Docker machine."""
    return (f"docker run -d --name scavenger-docker --restart unless-stopped --network host --user 0:0 --read-only "
            f"--cap-drop ALL --security-opt no-new-privileges --memory 64m "
            f"-v /var/run/docker.sock:/var/run/docker.sock:ro {IMAGE} -listenip=0.0.0.0 -proxyport={port} "
            f"-allowfrom={me} '-allowGET=(/version|/containers/json)'")


def fetch(ip: str, port: int, transport: httpx.BaseTransport | None = None) -> dict:
    with httpx.Client(base_url=f"http://{ip}:{port}", follow_redirects=False, timeout=10.0, transport=transport,
                      trust_env=False, headers={"User-Agent": "Scavenger"}) as http:
        def get(path: str) -> tuple[int, object]:
            try:
                with http.stream("GET", path) as r:
                    body = b""
                    for chunk in r.iter_bytes():
                        body += chunk
                        if len(body) > MAX_BYTES:
                            raise DockerError("That machine sent far more than a list of apps.")
                    code = r.status_code
            except httpx.ConnectError as e:
                if "refused" in str(e).lower():
                    raise DockerError(f"Nothing is running there on port {port}. Did the command finish without an "
                                      "error, and on the right machine?") from e
                raise DockerError("Couldn't reach that machine. Is it on?") from e
            except httpx.HTTPError as e:
                raise DockerError("Couldn't reach the helper on that machine. Is it running, and does a firewall let "
                                  "Scavenger through?") from e
            try:
                return code, json.loads(body) if code == 200 else None
            except ValueError:
                return code, None

        # Not asking for anything: checking that this would be refused.
        code, _ = get("/images/json")
        if code == 200:
            raise DockerError("Docker on that machine answers more than it should, perhaps to anyone on your network, "
                              "who could then take it over. Scavenger won't use it. Run the command shown here "
                              "instead, and close the port that's open now.")
        code, version = get("/version")
        if code == 403:
            raise DockerError("The helper is running but refused Scavenger. Scavenger's address may have changed: "
                              "remove the helper and run the command again.")
        code2, found = get("/containers/json")
        if code != 200 or code2 != 200 or not isinstance(version, dict) or not isinstance(found, list):
            raise DockerError("Something answered, but it isn't the Docker helper.")
    apps = [a for a in (tidy(c) for c in found[:MAX_APPS] if isinstance(c, dict)) if a]
    return {"version": clean_text(str(version.get("Version") or ""), 30),
            "apps": sorted(apps, key=lambda a: (a["group"] or a["name"], a["name"]))}


def tidy(c: dict) -> dict | None:
    """Only what the map needs. Commands, labels and mounts can hold secrets and are dropped."""
    names = c.get("Names")
    name = clean_text(str(names[0]).lstrip("/"), 80) if isinstance(names, list) and names else ""
    if not name:
        return None
    labels = c.get("Labels") if isinstance(c.get("Labels"), dict) else {}
    ports: dict[tuple[int, str], bool] = {}
    for p in c.get("Ports") if isinstance(c.get("Ports"), list) else []:
        n = p.get("PublicPort") if isinstance(p, dict) else None
        if isinstance(n, int) and 0 < n < 65536:
            key = (n, "udp" if p.get("Type") == "udp" else "tcp")
            here = str(p.get("IP") or "").startswith(("127.", "::1"))
            ports[key] = ports.get(key, True) and here
    image = clean_text(str(c.get("Image") or ""), 200).split("@")[0]
    return {"name": name, "image": "" if image.startswith("sha256:") else image,
            "group": clean_text(str(labels.get("com.docker.compose.project") or ""), 60) or None,
            "ports": [{"port": n, "proto": t, "local": here} for (n, t), here in sorted(ports.items())][:50]}


def rows(s: Session) -> list[Integration]:
    return list(s.scalars(select(Integration).where(Integration.kind.like("docker:%")).order_by(Integration.kind)))


def sync(engine: Engine, transport: httpx.BaseTransport | None = None) -> None:
    with engine.sessions() as s:
        todo = [(r.kind, _canonical(s, r.state["entity"]), r.state["port"], r.state.get("me")) for r in rows(s)]
        todo = [(kind, address(s, eid), port, was) for kind, eid, port, was in todo]
    for kind, ip, port, was in todo:
        found, error = None, None
        try:
            if ip is None:
                raise DockerError("Scavenger doesn't know this machine's address right now.")
            found = fetch(ip, port, transport)
        except DockerError as e:
            error = str(e)
            me = own_address(ip) if ip else None
            if was and me and was != me:
                error = (f"Scavenger's address changed from {was} to {me}, so the helper no longer trusts it. Remove "
                         "the helper (docker rm -f scavenger-docker) and run the new command.")
            log.warning("docker sync failed: %s", e)
        with engine.sessions.begin() as s:
            row = s.get(Integration, kind)
            if row is None:
                continue  # disconnected meanwhile
            row.error = error
            if found:
                row.state, row.checked_at = {**row.state, **found, "me": own_address(ip)}, now()
