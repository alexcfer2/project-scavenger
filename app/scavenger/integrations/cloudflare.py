"""Cloudflare Tunnels, read-only, through Cloudflare's API (docs/ACCESS.md). Opt-in: it contacts api.cloudflare.com.

What a tunnel makes public: each public address ("door"), where it leads, and whether Cloudflare asks for a login
first. Only GET requests to a fixed host. Public addresses of your connection and account names are never stored.

Cloudflare doesn't say what a token may do, so unlike Tailscale a too-powerful token can't be refused.
"""

from __future__ import annotations

import hashlib
import logging
import re
from urllib.parse import urlsplit

import httpx

from ..model.engine import Engine
from ..model.observations import clean_text
from ..model.store import Integration, now
from ..vault import Vault

log = logging.getLogger("scavenger.cloudflare")
API = "https://api.cloudflare.com"
ID = re.compile(r"^[0-9a-f-]{32,36}$")
MAX_PAGES, MAX_ACCOUNTS, MAX_TUNNELS, MAX_ZONES, MAX_DOORS = 20, 5, 50, 50, 200


class CloudflareError(RuntimeError):
    pass


class Refused(CloudflareError):
    """The token may not read this."""

    def __init__(self, text: str):
        super().__init__(text)
        self.text = text


class AccountNeeded(CloudflareError):
    """The token is fine, but a narrow one may not be allowed to say which account it belongs to."""

    def __init__(self) -> None:
        super().__init__("The token works, but Cloudflare doesn't say which account it's for. Add your Account ID.")


def account_id(text: str) -> str | None:
    """From an Account ID, or any dashboard address that contains it."""
    m = re.search(r"(?<![0-9a-f])[0-9a-f]{32}(?![0-9a-f])", text.lower())
    return m.group() if m else None


class Client:
    def __init__(self, token: str, transport: httpx.BaseTransport | None = None):
        self.http = httpx.Client(base_url=API, follow_redirects=False, timeout=15.0, transport=transport,
                                 headers={"Authorization": f"Bearer {token}", "User-Agent": "Scavenger"})

    def close(self) -> None:
        self.http.close()

    def get(self, path: str, **params: object) -> object:
        return self._page(path, params)[0]

    def _page(self, path: str, params: dict) -> tuple[object, int]:
        try:
            r = self.http.get("/client/v4" + path, params=params)
        except httpx.HTTPError as e:
            raise CloudflareError("Couldn't reach Cloudflare. Scavenger needs internet access for this.") from e
        if r.status_code in (400, 401, 403):
            raise Refused(r.text[:2000])
        try:
            data = r.json() if r.status_code == 200 else None
        except ValueError:
            data = None
        if not isinstance(data, dict) or not data.get("success"):
            raise CloudflareError(f"Cloudflare gave an answer Scavenger can't use ({r.status_code}). Try again later.")
        info = data.get("result_info")
        pages = info.get("total_pages") if isinstance(info, dict) else None
        if pages is None and isinstance(info, dict) and info.get("per_page") and info.get("total_count"):
            pages = -(-int(info["total_count"]) // int(info["per_page"]))
        return data.get("result"), int(pages or 1)

    def list(self, path: str, **params: object) -> list[dict]:
        out: list[dict] = []
        page = 1
        while page <= MAX_PAGES:
            result, pages = self._page(path, {**params, "per_page": 50, "page": page})
            out += [x for x in result if isinstance(x, dict)] if isinstance(result, list) else []
            if page >= pages:
                break
            page += 1
        return out

    def _accounts(self) -> list[dict]:
        try:
            found = self.list("/accounts")
        except Refused:
            try:
                self.get("/user/tokens/verify")
            except Refused as e:
                raise CloudflareError("Cloudflare didn't accept the token. Check that you copied all of it.") from e
            found = []
        if not found:
            raise AccountNeeded
        return found

    def inventory(self, account: str | None = None) -> dict:
        """Every tunnel with the addresses it makes public."""
        accounts = [{"id": account}] if account else self._accounts()
        out: dict = {"tunnels": [], "needs_dns": False, "knows_logins": True}
        readable = False
        for a in accounts[:MAX_ACCOUNTS]:
            base = f"/accounts/{a.get('id')}"
            if not ID.match(str(a.get("id"))):
                continue
            try:
                tunnels = self.list(f"{base}/cfd_tunnel", is_deleted="false")
            except Refused:
                continue
            readable = True
            apps = self._apps(base) if tunnels else []
            if apps is None:
                out["knows_logins"] = False
            private: dict[str, list[str]] = {}
            try:
                for r in self.list(f"{base}/teamnet/routes", is_deleted="false") if tunnels else []:
                    private.setdefault(str(r.get("tunnel_id")), []).append(clean_text(str(r.get("network")), 60))
            except Refused:
                pass
            cnames: dict[str, list[str]] | None = None
            for t in tunnels[:MAX_TUNNELS]:
                tid = str(t.get("id"))
                if not ID.match(tid):
                    continue
                in_file = t.get("config_src") == "local"
                rules: list[dict] = []
                if not in_file:
                    try:
                        conf = self.get(f"{base}/cfd_tunnel/{tid}/configurations")
                    except Refused:
                        conf = None
                    conf = conf.get("config") if isinstance(conf, dict) else None
                    rules = conf.get("ingress") if isinstance(conf, dict) else None
                    rules = [x for x in rules if isinstance(x, dict)] if isinstance(rules, list) else []
                else:
                    if cnames is None:
                        cnames = self._tunnel_names(str(a["id"]))
                    if cnames is None:
                        out["needs_dns"] = True
                    rules = [{"hostname": h} for h in (cnames or {}).get(tid, [])]
                doors = [d for d in (door(tid, x, apps) for x in rules[:MAX_DOORS]) if d]
                out["tunnels"].append({
                    "id": tid, "name": clean_text(str(t.get("name") or "Unnamed tunnel"), 100), "in_file": in_file,
                    "status": clean_text(str(t.get("status") or "unknown"), 20), "doors": doors,
                    "copies": copies(t), "networks": private.get(tid, [])[:50]})
        if not readable:
            raise CloudflareError("Cloudflare won't let this token read the tunnels in "
                                  + ("that account. Check the Account ID, and" if account else "your account. Check")
                                  + " that the token has Cloudflare Tunnel: Read and includes the right account.")
        return out

    def _apps(self, base: str) -> list[dict] | None:
        """Cloudflare Access logins. None: not allowed to look, so protection is unknown."""
        try:
            return self.list(f"{base}/access/apps")
        except Refused as e:
            return [] if "not_enabled" in e.text else None  # Access never switched on: nothing asks for a login

    def _tunnel_names(self, account: str) -> dict[str, list[str]] | None:
        """Tunnel id -> public addresses, from DNS. None: no zone can be read."""
        out: dict[str, list[str]] = {}
        read = False
        try:
            zones = self.list("/zones", **{"account.id": account})
        except Refused:
            return None
        for z in zones[:MAX_ZONES]:
            if not ID.match(str(z.get("id"))):
                continue
            try:
                records = self.list(f"/zones/{z['id']}/dns_records", type="CNAME")
            except Refused:
                continue
            read = True
            for r in records:
                content = str(r.get("content", "")).lower().rstrip(".")
                if content.endswith(".cfargotunnel.com"):
                    out.setdefault(content.removesuffix(".cfargotunnel.com"), []).append(str(r.get("name", "")))
        return out if read else None


def copies(tunnel: dict) -> int:
    """How many machines run this tunnel right now (it can run on several at once)."""
    conns = tunnel.get("connections")
    return min(10, len({c.get("client_id") for c in conns if isinstance(c, dict) and c.get("client_id")})
               if isinstance(conns, list) else 0)


def door(tunnel_id: str, rule: dict, apps: list[dict] | None) -> dict | None:
    """One public address. `host` None means Cloudflare doesn't say where it leads."""
    hostname = clean_text(str(rule.get("hostname") or ""), 253).lower()
    service = str(rule.get("service") or "")
    if not hostname or service.startswith("http_status:"):  # the "nothing here" rule at the end of every tunnel
        return None
    path = clean_text(str(rule.get("path") or ""), 200)
    scheme, host, port = None, None, None
    if service.startswith("unix"):
        scheme, host = "unix", "localhost"
    elif "://" in service:
        try:
            u = urlsplit(service)
            scheme, host, port = u.scheme[:10], clean_text(u.hostname or "", 253) or None, u.port
        except ValueError:
            pass
    elif service:
        scheme, host = clean_text(service, 20), "localhost"  # built into cloudflared: hello_world, bastion…
    if port is None:
        port = {"http": 80, "https": 443, "ssh": 22, "rdp": 3389, "smb": 445}.get(scheme or "")
    origin = rule.get("originRequest")
    access = origin.get("access") if isinstance(origin, dict) else None
    enforced = isinstance(access, dict) and access.get("required") is True
    key = hashlib.sha256(f"{tunnel_id}|{hostname}|{path}".encode()).hexdigest()[:16]
    return {"id": f"cf:{key}", "hostname": hostname, "path": path, "scheme": scheme, "host": host, "port": port,
            "protection": "login" if enforced else protection(hostname, apps)}


def _domains(app: dict) -> list[str]:
    found = [app.get("domain")]
    found += app.get("self_hosted_domains") if isinstance(app.get("self_hosted_domains"), list) else []
    for d in app.get("destinations") if isinstance(app.get("destinations"), list) else []:
        if isinstance(d, dict) and d.get("type") == "public":
            found.append(d.get("uri"))
    return [x.lower().removeprefix("https://").rstrip("/") for x in found if isinstance(x, str) and x]


def _covers(pattern: str, hostname: str) -> bool:
    if pattern == hostname:
        return True
    if "*" not in pattern or "*" in hostname:
        return False
    return re.fullmatch(re.escape(pattern).replace(r"\*", r"[^.]*"), hostname) is not None


def protection(hostname: str, apps: list[dict] | None) -> str:
    """'login' only when Cloudflare Access demonstrably covers the whole address. Anything less is 'partly',
    'open' or 'unknown': never claim more protection than is certain."""
    if apps is None:
        return "unknown"
    whole, some, skipped = False, False, False
    for app in apps:
        if app.get("type") in ("app_launcher", "warp", "saas", "bookmark", "biso", "infrastructure"):
            continue
        for domain in _domains(app):
            host, _, path = domain.partition("/")
            if not _covers(host, hostname):
                continue
            policies = app.get("policies")
            if isinstance(policies, list) and any(isinstance(p, dict) and p.get("decision") == "bypass"
                                                  for p in policies):
                skipped = True
            elif path and path != "*":
                some = True
            else:
                whole = True
    if whole:
        return "partly" if skipped else "login"
    return "partly" if some else "open"


def sync(engine: Engine, vault: Vault, transport: httpx.BaseTransport | None = None) -> int | None:
    """Refresh. Returns the number of public addresses, or None (not connected, or failed and recorded)."""
    with engine.sessions() as s:
        row = s.get(Integration, "cloudflare")
        if row is None:
            return None
        secret = row.secret
    found, error = None, None
    try:
        cred = vault.decrypt(secret, "cloudflare")
        client = Client(cred["token"], transport)
        try:
            found = client.inventory(cred.get("account"))
        finally:
            client.close()
    except CloudflareError as e:
        error = "Cloudflare refused the request." if isinstance(e, Refused) else str(e)
        log.warning("cloudflare sync failed: %s", error)
    with engine.sessions.begin() as s:
        row = s.get(Integration, "cloudflare")
        if row is None:
            return None  # disconnected meanwhile
        row.error, row.checked_at = error, now()
        if found is None:
            return None
        row.state = {**(row.state or {}), **found, "synced_at": now().isoformat()}
    doors = sum(len(t["doors"]) for t in found["tunnels"])
    log.info("cloudflare sync: %d tunnels, %d public addresses", len(found["tunnels"]), doors)
    return doors
