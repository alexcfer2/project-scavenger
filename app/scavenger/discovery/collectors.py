"""Collectors that need no credentials. Each returns plain results; scan.py turns them into observations.

- ARP sweep: through the `arpsweep` helper, the only privileged program (THREAT-MODEL.md §3).
- TCP connect: bounded async connects to a short list of common ports (gentle by default).
- mDNS: listens for advertised services.
- Reverse DNS: names from the local DNS server.
"""

from __future__ import annotations

import asyncio
import ipaddress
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


async def tcp_connect(targets: Iterable[str], ports: Iterable[int], concurrency: int = 64,
                      timeout: float = 1.0) -> list[OpenPort]:
    ports = list(ports)
    queue: asyncio.Queue = asyncio.Queue(maxsize=concurrency * 2)
    found: list[OpenPort] = []

    async def worker() -> None:
        while (item := await queue.get()) is not None:
            ip, port = item
            try:
                _, writer = await asyncio.wait_for(asyncio.open_connection(ip, port), timeout)
                writer.close()
                found.append(OpenPort(ip, port))
            except (OSError, TimeoutError):
                pass
        queue.task_done()

    workers = [asyncio.create_task(worker()) for _ in range(concurrency)]
    for ip in targets:
        for port in ports:
            await queue.put((ip, port))
    for _ in workers:
        await queue.put(None)
    await asyncio.gather(*workers)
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
