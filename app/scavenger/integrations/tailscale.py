"""Tailscale, read-only, through its public API (docs/ACCESS.md). Opt-in: it contacts api.tailscale.com.

Authentication: an OAuth client with read access to devices. Tailscale says what a credential may do, so one
that can do more than read is refused. Only the device list is fetched; nothing on the network is probed.
Account emails and public addresses are never stored.
"""

from __future__ import annotations

import ipaddress
import logging
from datetime import UTC, datetime, timedelta

import httpx

from ..model.engine import Engine
from ..model.observations import clean_text
from ..model.store import Integration, now
from ..vault import Vault

log = logging.getLogger("scavenger.tailscale")
API = "https://api.tailscale.com"
MAX_DEVICES = 1000


class TailscaleError(RuntimeError):
    pass


class Client:
    def __init__(self, client_id: str, secret: str, transport: httpx.BaseTransport | None = None):
        self.credentials = {"client_id": client_id, "client_secret": secret, "grant_type": "client_credentials"}
        self.http = httpx.Client(base_url=API, follow_redirects=False, timeout=15.0, transport=transport,
                                 headers={"User-Agent": "Scavenger"})

    def close(self) -> None:
        self.http.close()

    def _json(self, r: httpx.Response) -> dict:
        try:
            data = r.json()
        except ValueError:
            data = None
        if not isinstance(data, dict):
            raise TailscaleError("Tailscale sent an answer Scavenger doesn't understand.")
        return data

    def devices(self) -> list[dict]:
        try:
            r = self.http.post("/api/v2/oauth/token", data=self.credentials)
            if r.status_code in (400, 401, 403):
                raise TailscaleError("Tailscale didn't accept the credential. Check the client ID and secret.")
            if r.status_code != 200:
                raise TailscaleError(f"Tailscale answered {r.status_code}. Try again later.")
            token = self._json(r)
            scopes = str(token.get("scope", "")).split()
            if not scopes or any(not s.endswith(":read") for s in scopes):
                raise TailscaleError("This credential can do more than read, so Scavenger won't use it. Create one "
                                     "with only Devices > Core > Read.")
            r = self.http.get("/api/v2/tailnet/-/devices", params={"fields": "all"},
                              headers={"Authorization": f"Bearer {token.get('access_token', '')}"})
        except httpx.HTTPError as e:
            raise TailscaleError("Couldn't reach Tailscale. Scavenger needs internet access for this.") from e
        if r.status_code in (401, 403):
            raise TailscaleError("The credential can't read your devices. Give it Devices > Core > Read.")
        if r.status_code != 200:
            raise TailscaleError(f"Tailscale answered {r.status_code}. Try again later.")
        found = self._json(r).get("devices")
        if not isinstance(found, list):
            raise TailscaleError("Tailscale sent an answer Scavenger doesn't understand.")
        return [d for d in (tidy_device(x) for x in found[:MAX_DEVICES] if isinstance(x, dict)) if d]


def parse_time(value: object) -> datetime | None:
    try:
        t = datetime.fromisoformat(str(value))
    except ValueError:
        return None
    t = t if t.tzinfo else t.replace(tzinfo=UTC)
    return t if t.year > 2000 else None  # "0001-01-01" means "not set"


def _strings(value: object) -> list[str]:
    return [clean_text(x, 100) for x in value[:64] if isinstance(x, str)] if isinstance(value, list) else []


HOME_RANGES = [ipaddress.ip_network(n) for n in ("10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16")]


def home_addresses(endpoints: list[str]) -> list[str]:
    """The private addresses in 'ip:port' endpoints. Public ones are dropped, never stored."""
    out = set()
    for e in endpoints:
        try:
            ip = ipaddress.IPv4Address(e.rsplit(":", 1)[0])
        except ValueError:
            continue
        if any(ip in n for n in HOME_RANGES):
            out.add(str(ip))
    return sorted(out)


def tidy_device(d: dict) -> dict | None:
    """Only what the map needs."""
    node_id = clean_text(str(d.get("nodeId") or d.get("id") or ""), 64)
    if not node_id:
        return None
    seen, expires = parse_time(d.get("lastSeen")), parse_time(d.get("expires"))
    online = d.get("connectedToControl")
    if not isinstance(online, bool):
        online = bool(seen and now() - seen < timedelta(minutes=5))
    hostname, name = (clean_text(str(d.get(k) or ""), 120) for k in ("hostname", "name"))
    connectivity = d.get("clientConnectivity")
    return {
        "id": node_id, "name": name.split(".")[0] or hostname or "Unnamed device", "hostname": hostname,
        "os": clean_text(str(d.get("os") or ""), 30),
        "address": next((a for a in _strings(d.get("addresses")) if "." in a), None),
        "online": online, "last_seen": seen.isoformat() if seen else None,
        "expires": expires.isoformat() if expires and d.get("keyExpiryDisabled") is not True else None,
        "external": d.get("isExternal") is True, "routes": _strings(d.get("enabledRoutes")),
        "home_addresses": home_addresses(_strings(connectivity.get("endpoints"))
                                         if isinstance(connectivity, dict) else []),
    }


def sync(engine: Engine, vault: Vault, transport: httpx.BaseTransport | None = None) -> int | None:
    """Refresh the device list. Returns how many there are, or None (not connected, or failed and recorded)."""
    with engine.sessions() as s:
        row = s.get(Integration, "tailscale")
        if row is None:
            return None
        secret = row.secret
    devices, error = None, None
    try:
        cred = vault.decrypt(secret, "tailscale")
        client = Client(cred["client_id"], cred["secret"], transport)
        try:
            devices = client.devices()
        finally:
            client.close()
    except TailscaleError as e:
        error = str(e)
        log.warning("tailscale sync failed: %s", e)
    with engine.sessions.begin() as s:
        row = s.get(Integration, "tailscale")
        if row is None:
            return None  # disconnected meanwhile
        row.error, row.checked_at = error, now()
        if devices is not None:
            row.state = {**(row.state or {}), "devices": devices, "synced_at": now().isoformat()}
            log.info("tailscale sync: %d devices", len(devices))
    return len(devices) if devices is not None else None
