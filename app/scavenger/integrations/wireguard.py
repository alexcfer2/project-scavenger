"""WireGuard, read-only: who has a key to your network, and when each was last connected.

WireGuard has no status page of its own, so Scavenger reads one of two:
  wg-easy    its built-in one (Prometheus, switched on in its admin panel)
  exporter   a helper next to plain WireGuard on Linux (mindflavor/prometheus-wireguard-exporter)
OPNsense isn't read for this: the only privilege that shows WireGuard's status can also restart it.
Public keys and where people connect from are never stored.
"""

from __future__ import annotations

import hashlib
import ipaddress
import logging
import re
import secrets
from datetime import UTC, datetime, timedelta

import httpx
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..model.engine import Engine
from ..model.identity import _canonical
from ..model.observations import clean_text
from ..model.store import Integration, now
from ..vault import Vault
from .docker import address

log = logging.getLogger("scavenger.wireguard")
SOURCES = {"wgeasy": (51821, "/metrics/prometheus"), "exporter": (9586, "/metrics")}
IMAGE = "mindflavor/prometheus-wireguard-exporter:3.6.6"
MAX_BYTES, MAX_PEERS = 2_000_000, 500
ONLINE = timedelta(minutes=5)


class WireguardError(RuntimeError):
    pass


def new_kind() -> str:
    return f"wg:{secrets.token_hex(6)}"


def command(ip: str) -> str:
    """What to run next to plain WireGuard. It listens on the home address only."""
    return (f"docker run -d --name scavenger-wireguard --restart unless-stopped --network host --user 0:0 --read-only "
            f"--cap-drop ALL --cap-add NET_ADMIN --security-opt no-new-privileges --memory 32m {IMAGE} "
            f"-l {ip} -p {SOURCES['exporter'][0]}")


def fetch(ip: str, source: str, password: str = "", transport: httpx.BaseTransport | None = None) -> list[dict]:
    port, path = SOURCES[source]
    headers = {"User-Agent": "Scavenger"} | ({"Authorization": f"Bearer {password}"} if password else {})
    try:
        with httpx.Client(follow_redirects=False, timeout=10.0, transport=transport, trust_env=False) as http, \
                http.stream("GET", f"http://{ip}:{port}{path}", headers=headers) as r:
            body = b""
            for chunk in r.iter_bytes():
                body += chunk
                if len(body) > MAX_BYTES:
                    raise WireguardError("It sent far more than Scavenger expected.")
            code = r.status_code
    except httpx.ConnectError as e:
        if "refused" in str(e).lower():
            raise WireguardError(f"Nothing is running there on port {port}.") from e
        raise WireguardError("Couldn't reach that machine. Is it on?") from e
    except httpx.HTTPError as e:
        raise WireguardError("Couldn't reach it. Is it running, and does a firewall let Scavenger through?") from e
    if code in (401, 403):
        raise WireguardError("It didn't accept the password.")
    if source == "wgeasy" and code == 400:
        raise WireguardError("wg-easy is there, but Prometheus is switched off. Switch it on in Admin Panel > General.")
    text = body.decode("utf-8", "replace")
    if code != 200 or "wireguard_" not in text:
        raise WireguardError("Something answered, but it isn't WireGuard's status.")
    return parse(text)


_LINE = re.compile(r"^wireguard_latest_handshake_seconds\{(.*)\}\s+([0-9.eE+]+)\s*$")
_LABEL = re.compile(r'(\w+)="((?:[^"\\]|\\.)*)"')


def parse(text: str, at: datetime | None = None) -> list[dict]:
    at = at or datetime.now(UTC)
    out: dict[str, dict] = {}
    for line in text.splitlines():
        m = _LINE.match(line)
        if not m or len(out) >= MAX_PEERS:
            continue
        labels = {k: re.sub(r"\\(.)", r"\1", v) for k, v in _LABEL.findall(m.group(1))}
        if labels.get("enabled") == "false":
            continue  # switched off in wg-easy: it can't connect
        nets = [x.strip() for x in labels.get("allowed_ips", "").split(",")]
        nets += [labels.get("ipv4Address", "")]
        own, routes = [], []
        for n in nets:
            try:
                net = ipaddress.ip_network(n, strict=False)
            except ValueError:
                continue
            if net.version == 4:
                (own if net.prefixlen == 32 else routes).append(str(net.network_address) if net.prefixlen == 32
                                                                else str(net))
        key = "|".join([labels.get("interface", ""), labels.get("public_key") or
                        f"{labels.get('name')}/{labels.get('ipv4Address')}"])
        pid = hashlib.sha256(key.encode()).hexdigest()[:16]
        out[pid] = {"id": pid, "name": clean_text(labels.get("friendly_name") or labels.get("name") or "", 60),
                    "address": own[0] if own else None, "routes": routes[:16], "seen": seen(m.group(2), at)}
    return list(out.values())


def seen(value: str, at: datetime) -> str | None:
    """Last connected. The exporter gives a moment in time; wg-easy, despite its own help text, seconds ago."""
    try:
        n = float(value)
        if not 0 < n < 1e11:
            return None  # 0: never
        return (datetime.fromtimestamp(n, UTC) if n > 1e9 else at - timedelta(seconds=n)).isoformat()
    except (ValueError, OverflowError, OSError):
        return None


def rows(s: Session) -> list[Integration]:
    return list(s.scalars(select(Integration).where(Integration.kind.like("wg:%")).order_by(Integration.kind)))


def sync(engine: Engine, vault: Vault, transport: httpx.BaseTransport | None = None) -> None:
    with engine.sessions() as s:
        todo = [(r.kind, address(s, _canonical(s, r.state["entity"])), r.state["source"], r.secret) for r in rows(s)]
    for kind, ip, source, secret in todo:
        found, error = None, None
        try:
            if ip is None:
                raise WireguardError("Scavenger doesn't know this machine's address right now.")
            found = fetch(ip, source, vault.decrypt(secret, kind)["password"], transport)
        except (WireguardError, ValueError, KeyError) as e:
            error = str(e) if isinstance(e, WireguardError) else "The saved password can't be read. Connect it again."
            log.warning("wireguard sync failed: %s", error)
        with engine.sessions.begin() as s:
            row = s.get(Integration, kind)
            if row is None:
                continue
            row.error = error
            if found is not None:
                row.state, row.checked_at = {**row.state, "peers": found}, now()
