"""P0.3 resource spike (disposable). Measures memory and feasibility of the discovery approach in
docs/STACK-DECISION.md: own ARP/ICMP/TCP sweeps with raw sockets, NET_RAW only, bounded queues.

Prints counts and timings only, never addresses or MACs.
Run: docker run --rm --network host --cap-drop ALL --cap-add NET_RAW -m 512m -v $PWD:/s python:3.12-slim \
       sh -c "pip install -q -r /s/requirements.txt && python /s/spike.py"
"""
import asyncio, ipaddress, os, resource, socket, struct, sys, time

IFACE = os.environ.get("IFACE", "eth0")
RATE_PPS = int(os.environ.get("RATE_PPS", "200"))
PORTS = [22, 80, 443, 8006, 8123]


def rss_mb() -> float:
    with open("/proc/self/status") as f:
        for line in f:
            if line.startswith("VmRSS:"):
                return int(line.split()[1]) / 1024
    return 0.0


def peak_mb() -> float:
    return resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 1024


def report(label: str, **extra) -> None:
    bits = " ".join(f"{k}={v}" for k, v in extra.items())
    print(f"[{label:<28}] rss={rss_mb():6.1f}MB peak={peak_mb():6.1f}MB {bits}", flush=True)


def iface_info(name: str):
    mac = open(f"/sys/class/net/{name}/address").read().strip()
    import fcntl
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    ip = socket.inet_ntoa(fcntl.ioctl(s.fileno(), 0x8915, struct.pack("256s", name.encode()[:15]))[20:24])
    mask = socket.inet_ntoa(fcntl.ioctl(s.fileno(), 0x891B, struct.pack("256s", name.encode()[:15]))[20:24])
    return bytes.fromhex(mac.replace(":", "")), ip, ipaddress.ip_network(f"{ip}/{mask}", strict=False)


# ---------- ARP sweep with a raw AF_PACKET socket (needs NET_RAW) ----------
def arp_sweep(name: str, timeout: float = 2.0) -> dict:
    my_mac, my_ip, net = iface_info(name)
    s = socket.socket(socket.AF_PACKET, socket.SOCK_RAW, socket.htons(0x0806))
    s.bind((name, 0))
    s.setblocking(False)
    seen: set[bytes] = set()
    ips: set[str] = set()
    t0 = time.monotonic()
    gap = 1.0 / RATE_PPS
    targets = [h for h in net.hosts() if str(h) != my_ip]

    def drain():
        while True:
            try:
                pkt = s.recv(128)
            except BlockingIOError:
                return
            if len(pkt) >= 42 and pkt[20:22] == b"\x00\x02":  # ARP reply
                seen.add(pkt[22:28])
                ips.add(socket.inet_ntoa(pkt[28:32]))

    for h in targets:
        frame = (b"\xff" * 6 + my_mac + b"\x08\x06" + struct.pack("!HHBBH", 1, 0x0800, 6, 4, 1)
                 + my_mac + socket.inet_aton(my_ip) + b"\x00" * 6 + socket.inet_aton(str(h)))
        s.send(frame)
        drain()
        time.sleep(gap)
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        drain()
        time.sleep(0.05)
    s.close()
    return {"prefix": net.prefixlen, "targets": len(targets), "replies": len(seen),
            "seconds": round(time.monotonic() - t0, 1)}, sorted(ips)


# ---------- ICMP echo with a raw socket (needs NET_RAW) ----------
def icmp_ping(ip: str, timeout: float = 1.0) -> bool:
    s = socket.socket(socket.AF_INET, socket.SOCK_RAW, socket.IPPROTO_ICMP)
    s.settimeout(timeout)
    hdr = struct.pack("!BBHHH", 8, 0, 0, 0x5c, 1) + b"scavenger"
    csum = 0
    for i in range(0, len(hdr), 2):
        csum += (hdr[i] << 8) + (hdr[i + 1] if i + 1 < len(hdr) else 0)
    csum = (csum >> 16) + (csum & 0xFFFF); csum = ~(csum + (csum >> 16)) & 0xFFFF
    s.sendto(hdr[:2] + struct.pack("!H", csum) + hdr[4:], (ip, 0))
    try:
        while True:
            data, addr = s.recvfrom(1024)
            if addr[0] == ip and data[20] == 0:
                return True
    except socket.timeout:
        return False
    finally:
        s.close()


# ---------- bounded async TCP connect ----------
async def tcp_scan(targets, ports, concurrency=100, timeout=1.0) -> dict:
    q: asyncio.Queue = asyncio.Queue(maxsize=concurrency * 2)
    open_count = 0
    done = 0

    async def worker():
        nonlocal open_count, done
        while True:
            item = await q.get()
            if item is None:
                q.task_done(); return
            ip, port = item
            try:
                _, w = await asyncio.wait_for(asyncio.open_connection(ip, port), timeout)
                w.close()
                open_count += 1
            except Exception:
                pass
            done += 1
            q.task_done()

    workers = [asyncio.create_task(worker()) for _ in range(concurrency)]
    t0 = time.monotonic()
    for ip in targets:
        for p in ports:
            await q.put((ip, p))
    for _ in workers:
        await q.put(None)
    await asyncio.gather(*workers)
    return {"probes": done, "open": open_count, "seconds": round(time.monotonic() - t0, 1)}


def loopback_16():
    """65,534 targets in 127.42.0.0/16: all loop back to this host, so nothing leaves it."""
    for h in ipaddress.ip_network("127.42.0.0/16").hosts():
        yield str(h)


async def mdns_listen(seconds: float) -> dict:
    from zeroconf import IPVersion
    from zeroconf.asyncio import AsyncServiceBrowser, AsyncZeroconf
    types = ["_http._tcp.local.", "_googlecast._tcp.local.", "_hap._tcp.local.", "_ipp._tcp.local.",
             "_smb._tcp.local.", "_airplay._tcp.local.", "_spotify-connect._tcp.local.", "_home-assistant._tcp.local."]
    found: set[str] = set()

    def on_change(zeroconf, service_type, name, state_change):
        found.add(name)

    azc = AsyncZeroconf(ip_version=IPVersion.V4Only)
    browser = AsyncServiceBrowser(azc.zeroconf, types, handlers=[on_change])
    await asyncio.sleep(seconds)
    await browser.async_cancel()
    await azc.async_close()
    return {"services": len(found)}


def main() -> None:
    print(f"python {sys.version.split()[0]}, uid={os.getuid()}")
    report("start")
    import fastapi, pydantic, sqlalchemy, httpx  # noqa: F401  the app's baseline imports
    report("fastapi+pydantic+sqla+httpx")
    import zeroconf  # noqa: F401
    report("+zeroconf")

    r, hosts = arp_sweep(IFACE)
    report("arp sweep (own subnet)", **r)

    gw = hosts[0] if hosts else None
    if gw:
        t0 = time.monotonic(); ok = icmp_ping(gw)
        report("icmp echo (1 host)", reply=ok, ms=round((time.monotonic() - t0) * 1000))

    r = asyncio.run(tcp_scan(hosts, PORTS))
    report("tcp connect (found hosts)", hosts=len(hosts), ports=len(PORTS), **r)

    r = asyncio.run(tcp_scan(loopback_16(), [9], concurrency=200, timeout=0.5))
    report("tcp /16 bounded (loopback)", **r)

    r = asyncio.run(mdns_listen(10))
    report("mdns browse 10s", **r)

    from scapy.layers.l2 import ARP, Ether  # noqa: F401
    report("+scapy selective import")
    import scapy.all  # noqa: F401
    report("+scapy.all")


if __name__ == "__main__":
    main()
