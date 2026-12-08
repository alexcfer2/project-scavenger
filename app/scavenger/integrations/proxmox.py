"""Proxmox VE, read-only, through its REST API (docs/ACCESS.md).

Authentication: an API token (`user@realm!tokenid` + secret) with the PVEAuditor role on `/`.
TLS: the node's self-signed certificate is pinned on first connection, exactly like the router (opnsense.py):
fetched without credentials, stored, and from then on the only certificate trusted.
Only GET requests to a fixed list of paths are made.
"""

from __future__ import annotations

import re
import ssl

import httpx

from .opnsense import OPNsenseError as _Base  # same error semantics
from .opnsense import fetch_certificate, normalise_url, pinned_context


class ProxmoxError(_Base):
    pass


TOKEN_ID = re.compile(r"^[A-Za-z0-9._-]+@[A-Za-z0-9._-]+![A-Za-z0-9._-]+$")


def check_token_id(token_id: str) -> str:
    token_id = token_id.strip()
    if not TOKEN_ID.match(token_id):
        raise ProxmoxError("The token ID looks like user@realm!name, for example monitor@pve!readonly.")
    return token_id


class Client:
    def __init__(self, url: str, token_id: str, secret: str, cert_pem: str | None = None,
                 transport: httpx.BaseTransport | None = None, timeout: float = 8.0):
        try:
            self.url = normalise_url(url if re.search(r":\d+", url) else url.rstrip("/") + ":8006")
        except _Base as e:
            if "unencrypted" in str(e):
                raise ProxmoxError("Use its https:// address. Over http:// the token would cross your network "
                                   "unencrypted.") from e
            raise ProxmoxError("Use the address of the Proxmox web interface, like https://proxmox.lan:8006") from e
        self.cert_pem = cert_pem
        self.first = cert_pem is None
        verify: ssl.SSLContext | bool = True
        if self.url.startswith("https://") and transport is None:
            if self.cert_pem is None:
                try:
                    self.cert_pem = fetch_certificate(self.url, timeout)
                except _Base as e:
                    raise ProxmoxError(f"Couldn't reach Proxmox at {self.url}.") from e
            verify = pinned_context(self.cert_pem)
        self.http = httpx.Client(
            base_url=self.url, verify=verify, follow_redirects=False, timeout=timeout, transport=transport,
            headers={"Authorization": f"PVEAPIToken={check_token_id(token_id)}={secret.strip()}",
                     "User-Agent": "Scavenger (homelab inventory, read-only)"})

    def close(self) -> None:
        self.http.close()

    def get(self, path: str) -> list | dict:
        try:
            r = self.http.get("/api2/json" + path)
        except httpx.ConnectError as e:
            if "CERTIFICATE_VERIFY_FAILED" in str(e) and not self.first:
                raise ProxmoxError("Proxmox presented a different certificate than when it was connected, so "
                                   "Scavenger didn't send the token. If you replaced it, connect again.") from e
            raise ProxmoxError(f"Couldn't reach Proxmox at {self.url}.") from e
        except httpx.HTTPError as e:
            raise ProxmoxError(f"Couldn't reach Proxmox at {self.url}.") from e
        if r.status_code == 401:
            raise ProxmoxError("Proxmox didn't accept the token. Check the token ID and secret.")
        if r.status_code == 403:
            raise ProxmoxError("The token works but may not read this. Give the user and the token the "
                               "PVEAuditor role on / (Datacenter → Permissions).")
        if r.status_code != 200:
            raise ProxmoxError(f"Proxmox answered {r.status_code}.")
        return r.json().get("data") or []

    def inventory(self) -> dict:
        """Nodes, and every VM and container with its node, status and network cards."""
        resources = self.get("/cluster/resources")
        nodes = [r for r in resources if r.get("type") == "node"]
        guests = [r for r in resources if r.get("type") in ("qemu", "lxc") and not r.get("template")]
        for g in guests:
            try:
                cfg = self.get(f"/nodes/{g['node']}/{g['type']}/{int(g['vmid'])}/config")
            except (ProxmoxError, KeyError, ValueError):
                cfg = {}
            g["nics"] = parse_nics(cfg if isinstance(cfg, dict) else {})
            g["hostname"] = (cfg or {}).get("hostname") if isinstance(cfg, dict) else None
        node_nics = {}
        for n in nodes:
            try:
                node_nics[n["node"]] = self.get(f"/nodes/{n['node']}/network")
            except (ProxmoxError, KeyError):
                node_nics[n["node"]] = []
        node_info = {}
        for n in nodes:
            try:
                st = self.get(f"/nodes/{n['node']}/status")
                cpu = st.get("cpuinfo", {}) if isinstance(st, dict) else {}
                node_info[n["node"]] = {"product": "Proxmox VE", "cpu": cpu.get("model"), "cores": cpu.get("cpus"),
                                        "memory_gb": round((st.get("memory") or {}).get("total", 0) / 2**30, 1),
                                        "version": (str(st.get("pveversion", "")).split("/") + [None, None])[1]}
            except (ProxmoxError, KeyError, AttributeError):
                node_info[n["node"]] = {}
        return {"cluster": self.cluster(), "nodes": nodes, "guests": guests, "node_networks": node_nics,
                "node_info": node_info}

    def cluster(self) -> str | None:
        """The cluster's name, if this server is in one."""
        try:
            found = self.get("/cluster/status")
        except ProxmoxError:
            return None
        return next((str(x.get("name"))[:80] for x in found if isinstance(x, dict) and x.get("type") == "cluster"
                     and x.get("name")), None)

    def check(self) -> dict:
        perms = self.get("/access/permissions")
        if not perms:  # Proxmox still lists nodes, but nothing inside them
            raise ProxmoxError(
                "The token works, but Proxmox gives it no permissions. In Datacenter → Permissions, give the "
                "PVEAuditor role on / to the user and also to the token (with Privilege Separation, it needs both).")
        inv = self.inventory()
        return {"cluster": inv["cluster"], "names": [str(n.get("node")) for n in inv["nodes"]],
                "nodes": len(inv["nodes"]), "guests": len(inv["guests"]),
                "running": sum(1 for g in inv["guests"] if g.get("status") == "running")}


def physical_nics(networks: list[dict]) -> list[dict]:
    """A node's real network ports, and the address reached through each (its own, or its bridge's or bond's)."""
    ifaces = [i for i in networks if isinstance(i, dict) and i.get("iface")]

    def over(name: str, seen: frozenset = frozenset()) -> list[dict]:
        users = [i for i in ifaces if i["iface"] not in seen
                 and name in f"{i.get('bridge_ports') or ''} {i.get('slaves') or ''}".split()]
        return [x for u in users for x in (u, *over(u["iface"], seen | {u["iface"]}))]
    out = []
    for i in ifaces:
        if i.get("type") == "eth":
            chain = [i, *over(i["iface"])]
            out.append({"nic": str(i["iface"])[:20], "used": len(chain) > 1 or bool(i.get("address")),
                        "addresses": [str(c["address"]) for c in chain if c.get("address")]})
    return sorted(out, key=lambda n: n["nic"])[:16]


_NIC = re.compile(r"^net\d+$")
_MAC = re.compile(r"([0-9A-Fa-f]{2}(?::[0-9A-Fa-f]{2}){5})")


def parse_nics(cfg: dict) -> list[dict]:
    """`net0: virtio=BC:24:11:..,bridge=vmbr0,tag=10` (VM) or `name=eth0,hwaddr=..,ip=dhcp` (LXC)."""
    out = []
    for key, value in cfg.items():
        if not _NIC.match(str(key)):
            continue
        parts = dict(p.split("=", 1) for p in str(value).split(",") if "=" in p)
        mac = parts.get("hwaddr") or next((m.group(1) for m in [_MAC.search(str(value))] if m), None)
        ip = parts.get("ip", "")
        out.append({"id": key, "mac": mac.upper() if mac else None, "bridge": parts.get("bridge"),
                    "vlan": int(parts["tag"]) if str(parts.get("tag", "")).isdigit() else None,
                    "ip": ip.split("/")[0] if ip and ip not in ("dhcp", "manual") else None})
    return out
