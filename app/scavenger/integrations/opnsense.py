"""OPNsense, read-only, through its REST API (docs/ACCESS.md).

Authentication: an API key and secret of a user with read-only page privileges (HTTP basic auth).
TLS: home routers use self-signed certificates, so the certificate is pinned on first connection: it is fetched
*without* credentials, shown to the user as a SHA-256 fingerprint, stored, and from then on it is the only
certificate trusted. The key is never sent to a server that presents another one (THREAT-MODEL.md §4.5).
Only GET requests to a fixed list of paths are ever made; redirects are not followed.
"""

from __future__ import annotations

import hashlib
import re
import ssl
from dataclasses import dataclass, field
from urllib.parse import urlsplit

import httpx

# What Scavenger reads, and the OPNsense privilege that allows it. Each is optional: whatever works is used.
# Newer OPNsense versions check privileges against snake_case paths (get_arp); older ones use camelCase.
CAPABILITIES = {
    "arp": (("/api/diagnostics/interface/get_arp", "/api/diagnostics/interface/getArp"), "Diagnostics: ARP Table",
            "devices on every network, with their hardware addresses"),
    "interfaces": (("/api/interfaces/overview/interfaces_info", "/api/interfaces/overview/interfacesInfo"),
                   "Status: Interfaces", "your networks (VLANs) and the internet (WAN) connection"),
    "gateways": (("/api/routes/gateway/status",), "Status: Gateways", "whether the internet connection is up"),
    "system": (("/api/diagnostics/system/system_information", "/api/diagnostics/system/systemInformation"),
               "Lobby: Dashboard", "the router's own hardware and version"),
    "leases": (("/api/dnsmasq/leases/search", "/api/kea/leases4/search", "/api/dhcpv4/leases/search_lease",
                "/api/dhcpv4/leases/searchLease"), "Status: DHCP leases", "device names from DHCP"),
}


class OPNsenseError(RuntimeError):
    pass


def normalise_url(url: str) -> str:
    url = url.strip().rstrip("/")
    if not re.match(r"^https?://", url):
        url = "https://" + url
    parts = urlsplit(url)
    if parts.scheme not in ("http", "https") or not parts.hostname or parts.path not in ("", "/") or parts.query:
        raise OPNsenseError("Use the address of the OPNsense web interface, like https://router.lan")
    if parts.scheme == "http":
        raise OPNsenseError("Use its https:// address. Over http:// the key would cross your network unencrypted.")
    if parts.hostname.startswith("169.254."):
        raise OPNsenseError("That address isn't allowed.")
    return f"{parts.scheme}://{parts.netloc}"


@dataclass
class Check:
    capabilities: dict[str, dict] = field(default_factory=dict)
    cert_pem: str | None = None

    @property
    def any_ok(self) -> bool:
        return any(c["ok"] for c in self.capabilities.values())


def fingerprint(pem: str) -> str:
    digest = hashlib.sha256(ssl.PEM_cert_to_DER_cert(pem)).hexdigest().upper()
    return ":".join(digest[i : i + 2] for i in range(0, len(digest), 2))


def fetch_certificate(url: str, timeout: float = 8.0) -> str:
    """The server's certificate, fetched without sending anything but a TLS handshake."""
    parts = urlsplit(url)
    try:
        return ssl.get_server_certificate((parts.hostname, parts.port or 443), timeout=timeout)
    except OSError as e:
        raise OPNsenseError(f"Couldn't reach OPNsense at {url}.") from e


NO_CHECK_TIME = 0x200000  # OpenSSL X509_V_FLAG_NO_CHECK_TIME


def pinned_context(pem: str) -> ssl.SSLContext:
    """Trust exactly this certificate (self-signed is fine), nothing else.

    Its dates are not checked: home routers' self-signed certificates often expire (OPNsense's default lasts about
    13 months), and for a pinned certificate the trust comes from it being exactly this one. The expiry is shown
    to the user instead.
    """
    ctx = ssl.create_default_context(cadata=pem)
    ctx.check_hostname = False  # the pin is stronger than a name check, and home routers are reached by IP
    ctx.verify_flags = ssl.VerifyFlags(int(ctx.verify_flags | ssl.VERIFY_X509_PARTIAL_CHAIN) | NO_CHECK_TIME)
    return ctx


def certificate_expiry(pem: str):  # noqa: ANN201
    from cryptography import x509
    return x509.load_pem_x509_certificate(pem.encode()).not_valid_after_utc


class Client:
    def __init__(self, url: str, key: str, secret: str, cert_pem: str | None = None,
                 transport: httpx.BaseTransport | None = None, timeout: float = 8.0):
        self.url = normalise_url(url)
        self.cert_pem = cert_pem
        self.first = cert_pem is None
        verify: ssl.SSLContext | bool = True
        if self.url.startswith("https://") and transport is None:
            if self.cert_pem is None:  # first connection: trust on first use, shown to the user
                self.cert_pem = fetch_certificate(self.url, timeout)
            verify = pinned_context(self.cert_pem)
        self.http = httpx.Client(base_url=self.url, auth=(key, secret), verify=verify, follow_redirects=False,
                                 timeout=timeout, transport=transport,
                                 headers={"User-Agent": "Scavenger (homelab inventory, read-only)"})

    def close(self) -> None:
        self.http.close()

    def get(self, path: str) -> tuple[int, object]:
        try:
            r = self.http.get(path)
        except httpx.ConnectError as e:
            if "CERTIFICATE_VERIFY_FAILED" in str(e):
                if self.first:
                    raise OPNsenseError("Scavenger couldn't verify OPNsense's certificate, so it didn't send the key. "
                                        f"Details: {str(e)[:160]}") from e
                raise OPNsenseError(
                    "OPNsense presented a different certificate than when it was connected, so Scavenger didn't "
                    "send the key. If you replaced the certificate, connect again.") from e
            raise OPNsenseError(f"Couldn't reach OPNsense at {self.url}.") from e
        except httpx.HTTPError as e:
            raise OPNsenseError(f"Couldn't reach OPNsense at {self.url}.") from e
        if r.status_code == 401:
            raise OPNsenseError("OPNsense didn't accept the key. Check that the key and secret are right.")
        if r.status_code in (301, 302, 307, 308):
            raise OPNsenseError("OPNsense redirected the request: use its https:// address.")
        try:
            data = r.json() if r.status_code == 200 else None
        except ValueError:
            data = None
        return r.status_code, data

    def check(self) -> Check:
        """Try each capability once. Raises only when OPNsense can't be reached or rejects the key."""
        result = Check()
        for name, (paths, privilege, gives) in CAPABILITIES.items():
            ok, working, statuses = False, None, []
            for p in paths:
                status, data = self.get(p)
                statuses.append(status)
                if status == 200 and data is not None:
                    ok, working = True, p
                    break
            result.capabilities[name] = {"ok": ok, "privilege": privilege, "gives": gives, "path": working,
                                         "status": "ok" if ok else "forbidden" if 403 in statuses else "unavailable"}
        result.cert_pem = self.cert_pem
        return result


def parse_key_file(text: str) -> tuple[str, str]:
    """OPNsense's apikey.txt: lines `key=...` and `secret=...`."""
    values = {}
    for line in text.splitlines()[:20]:
        k, sep, v = line.strip().partition("=")
        if sep and k.strip().lower() in ("key", "secret"):
            values[k.strip().lower()] = v.strip()
    if not values.get("key") or not values.get("secret"):
        raise OPNsenseError("That doesn't look like an OPNsense apikey.txt (it should have key= and secret= lines).")
    return values["key"], values["secret"]
