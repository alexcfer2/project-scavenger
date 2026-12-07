"""Collectors that need no credentials. Each returns plain results; scan.py turns them into observations.

- ARP sweep: through the `arpsweep` helper, with `pinger`, the only privileged programs (THREAT-MODEL.md §3).
- TCP connect: bounded async connects to a short list of common ports (gentle by default).
- mDNS: listens for advertised services.
- Reverse DNS: names from the local DNS server.
"""

from __future__ import annotations

import asyncio
import ipaddress
import random
import re
import socket
from collections.abc import Iterable
from dataclasses import dataclass

_LINE = re.compile(r"^(\d{1,3}(?:\.\d{1,3}){3}) ([0-9A-F]{2}(?::[0-9A-F]{2}){5})$")


class CollectorError(RuntimeError):
    pass


def parse_arpsweep(output: str, network: ipaddress.IPv4Network) -> list[tuple[str, str]]:
    """Parse helper output defensively: only well-formed lines for addresses inside the swept network."""
    found = []
    for line in output.splitlines()[:65536]:
        m = _LINE.match(line.strip())
        if m and ipaddress.ip_address(m.group(1)) in network:
            found.append((m.group(1), m.group(2)))
    return found


async def arp_sweep(helper: str, interface: str, network: ipaddress.IPv4Network, rate_pps: int,
                    wait_ms: int = 2000) -> list[tuple[str, str]]:
    timeout = network.num_addresses / max(rate_pps, 1) + wait_ms / 1000 + 30
    proc = await asyncio.create_subprocess_exec(
        helper, interface, str(network), str(rate_pps), str(wait_ms),
        stdin=asyncio.subprocess.DEVNULL, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE)
    try:
        out, err = await asyncio.wait_for(proc.communicate(), timeout)
    except TimeoutError as e:
        proc.kill()
        raise CollectorError("ARP sweep timed out") from e
    if proc.returncode != 0:
        raise CollectorError(err.decode(errors="replace").strip()[:200] or f"arpsweep exited {proc.returncode}")
    return parse_arpsweep(out.decode(errors="replace"), network)


@dataclass(frozen=True)
class OpenPort:
    ip: str
    port: int


async def tcp_connect(targets: Iterable[str], ports: Iterable[int], concurrency: int = 32,
                      timeout: float = 1.5, gap: float = 0.0) -> list[OpenPort]:
    """One TCP connect per (host, port). With `gap`, each host's ports are tried one at a time with a randomised
    pause in between, so no host (and no firewall in between) ever sees a burst of ports (NETWORK-SAFETY.md)."""
    ports = list(ports)
    hosts = list(dict.fromkeys(targets))
    sem = asyncio.Semaphore(concurrency)
    found: list[OpenPort] = []

    async def one_host(ip: str) -> None:
        async with sem:
            order = ports[:]
            random.shuffle(order)
            for i, port in enumerate(order):
                if i and gap:
                    await asyncio.sleep(gap * random.uniform(0.7, 1.3))
                try:
                    _, writer = await asyncio.wait_for(asyncio.open_connection(ip, port), timeout)
                    writer.close()
                    found.append(OpenPort(ip, port))
                except (OSError, TimeoutError):
                    pass

    if gap:
        await asyncio.sleep(random.uniform(0, gap))  # don't start every host at the same moment
    await asyncio.gather(*(one_host(ip) for ip in hosts))
    return sorted(found, key=lambda o: (ipaddress.ip_address(o.ip), o.port))


@dataclass(frozen=True)
class MdnsService:
    ip: str
    type: str
    name: str
    server: str


MDNS_TYPES = ["_http._tcp.local.", "_https._tcp.local.", "_googlecast._tcp.local.", "_airplay._tcp.local.",
              "_raop._tcp.local.", "_hap._tcp.local.", "_ipp._tcp.local.", "_printer._tcp.local.",
              "_smb._tcp.local.", "_afpovertcp._tcp.local.", "_ssh._tcp.local.", "_home-assistant._tcp.local.",
              "_esphomelib._tcp.local.", "_spotify-connect._tcp.local.", "_sonos._tcp.local.",
              "_workstation._tcp.local.", "_device-info._tcp.local.", "_mqtt._tcp.local."]


async def mdns_browse(seconds: float) -> list[MdnsService]:
    if seconds <= 0:
        return []
    from zeroconf import IPVersion, ServiceStateChange
    from zeroconf.asyncio import AsyncServiceBrowser, AsyncServiceInfo, AsyncZeroconf

    names: set[tuple[str, str]] = set()

    def on_change(zeroconf, service_type, name, state_change) -> None:  # noqa: ANN001
        if state_change is ServiceStateChange.Added:
            names.add((service_type, name))

    azc = AsyncZeroconf(ip_version=IPVersion.V4Only)
    try:
        browser = AsyncServiceBrowser(azc.zeroconf, MDNS_TYPES, handlers=[on_change])
        await asyncio.sleep(seconds)
        await browser.async_cancel()
        out = []
        for stype, name in list(names)[:512]:
            info = AsyncServiceInfo(stype, name)
            if not await info.async_request(azc.zeroconf, 1500):
                continue
            for ip in info.parsed_addresses(IPVersion.V4Only):
                out.append(MdnsService(ip, stype.removesuffix(".local."), name.removesuffix("." + stype),
                                       (info.server or "").rstrip(".")))
        return out
    finally:
        await azc.async_close()


async def reverse_dns(ips: Iterable[str], concurrency: int = 8, timeout: float = 4.0) -> dict[str, str]:
    """Names from the local DNS server. Gentle on small home DNS servers; one retry for slow answers."""
    loop = asyncio.get_running_loop()
    sem = asyncio.Semaphore(concurrency)
    names: dict[str, str] = {}

    async def one(ip: str) -> None:
        async with sem:
            try:
                host, _ = await asyncio.wait_for(loop.getnameinfo((ip, 0), socket.NI_NAMEREQD), timeout)
                if host and host != ip:
                    names[ip] = host
            except (OSError, TimeoutError):
                pass

    ips = list(ips)
    await asyncio.gather(*(one(ip) for ip in ips))
    missing = [ip for ip in ips if ip not in names]
    if missing:
        await asyncio.gather(*(one(ip) for ip in missing))
    return names


# ---- web interfaces ------------------------------------------------------------------------------------
WEB_PORTS = {80, 443, 2283, 3000, 5000, 5001, 8000, 8006, 8080, 8081, 8123, 8443, 8888, 9000, 9090, 9443, 32400}
TLS_FIRST = {443, 5001, 8006, 8443, 9443}
_TITLE = re.compile(rb"<title[^>]*>(.*?)</title>", re.IGNORECASE | re.DOTALL)


@dataclass(frozen=True)
class WebPage:
    ip: str
    port: int
    url: str
    status: int
    title: str
    server: str
    redirect: str  # Location header, if it redirects


async def _fetch(client, url: str, max_bytes: int = 65536):  # noqa: ANN001, ANN202
    async with client.stream("GET", url) as r:
        body = b""
        async for chunk in r.aiter_bytes():
            body += chunk
            if len(body) >= max_bytes:
                break
        return r, body


async def web_pages(targets: Iterable[tuple[str, int]], concurrency: int = 4, timeout: float = 3.0,
                    limit: int = 256) -> list[WebPage]:
    """Read only the home page of each web port: status, <title>, Server header and any redirect.

    One GET per port, no redirects followed, no links, no forms: identification, not probing
    (THREAT-MODEL.md §4.4). Certificates are not verified here because home devices use self-signed ones;
    nothing is sent but a plain request.
    """
    import httpx

    sem = asyncio.Semaphore(concurrency)
    out: list[WebPage] = []

    async def one(client, ip: str, port: int) -> None:  # noqa: ANN001
        async with sem:
            schemes = ("https", "http") if port in TLS_FIRST else ("http", "https")
            for scheme in schemes:
                url = f"{scheme}://{ip}:{port}/"
                try:
                    r, body = await asyncio.wait_for(_fetch(client, url), timeout + 1)
                except Exception:  # noqa: BLE001  wrong scheme, TLS error, timeout: try the other / give up
                    continue
                m = _TITLE.search(body)
                title = re.sub(r"\s+", " ", m.group(1).decode("utf-8", "replace")).strip() if m else ""
                out.append(WebPage(ip, port, url, r.status_code, title[:200], r.headers.get("server", "")[:100],
                                   r.headers.get("location", "")[:300] if 300 <= r.status_code < 400 else ""))
                return

    limits = httpx.Limits(max_connections=concurrency, max_keepalive_connections=0)
    async with httpx.AsyncClient(verify=False, follow_redirects=False, timeout=timeout, limits=limits,  # noqa: S501
                                 headers={"User-Agent": "Scavenger (homelab inventory)"}) as client:
        await asyncio.gather(*(one(client, ip, port) for ip, port in list(targets)[:limit]))
    return out
