"""A made-up home, run through Scavenger's real code, for screenshots and the demo site: nothing here exists.

    docker run --rm -i -p 127.0.0.1:8090:8090 --tmpfs /data scavenger:latest python - < tools/demo/demo.py

Then open http://localhost:8090 and sign in as demo / demo-password-123.
"""

import asyncio
import datetime as dt
import ipaddress
import os
import random
from pathlib import Path

import httpx
import uvicorn
from fastapi.testclient import TestClient

from scavenger.api import create_app
from scavenger.auth import SetupCode
from scavenger.config import Config
from scavenger.discovery.collectors import OpenPort, WebPage
from scavenger.discovery.scan import Scanner
from scavenger.discovery.scopes import Segment
from scavenger.integrations import cloudflare, docker, hypervisor_sync, nas, router_sync, tailscale
from scavenger.integrations.nas import IF, IFX, IP, STORE, SYN, SYS
from scavenger.model.engine import Engine
from scavenger.model.store import PingBucket, SpeedTest, open_store
from scavenger.monitor import Monitor, bucket
from scavenger.vault import Vault

random.seed(7)
DATA = Path(os.environ.get("SCAVENGER_DATA", "/data"))
NOW = dt.datetime.now(dt.UTC)

# name: (address, open ports, what its web page is called, what it is)
SERVERS = {
    "router": (1, [22, 443], "Login | OPNsense", None), "pve1": (10, [22, 8006], "pve1 - Proxmox Virtual Environment", None),
    "nas": (20, [445, 5001], "Synology DiskStation", "nas"), "docker": (31, [22], "", "server"),
    "homeassistant": (32, [8123], "Home Assistant", "server"), "pihole": (33, [53, 80], "Pi-hole", "server"),
    "media": (34, [22], "", "server"), "nextcloud": (35, [443], "Nextcloud", "server"), "scavenger": (5, [], "", "server"),
}
HOME = {
    "wifi-upstairs": (2, "Ubiquiti Inc", "access_point"), "office-desktop": (11, "ASUSTek", "computer"),
    "family-laptop": (12, "Intel Corporate", "computer"), "sams-phone": (13, "", "phone"), "robins-phone": (14, "", "phone"),
    "kitchen-tablet": (15, "", "tablet"), "living-room-tv": (16, "LG Electronics", "tv_media"),
    "printer": (17, "Brother Industries", "printer"),
}
IOT = {
    "camera-driveway": (11, "Reolink", "camera"), "camera-garage": (12, "Reolink", "camera"),
    "camera-door": (13, "Reolink", "camera"), "hue-bridge": (20, "Signify", "sensor_hub"),
    "thermostat": (21, "ecobee", "iot_other"), "washing-machine-plug": (22, "Espressif", "smart_plug_switch"),
    "robot-vacuum": (23, "Espressif", "iot_other"), "kitchen-speaker": (24, "Sonos", "speaker_assistant"),
}
GUESTS = {"docker": ("lxc", 101), "homeassistant": ("qemu", 102), "pihole": ("lxc", 103), "media": ("lxc", 104),
          "nextcloud": ("lxc", 105)}
APPS = [("immich_server", "ghcr.io/immich-app/immich-server:release", "immich", 2283), ("immich_postgres", "postgres:14", "immich", None),
        ("vaultwarden", "vaultwarden/server:latest", "vaultwarden", 8081), ("paperless", "ghcr.io/paperless-ngx/paperless-ngx", "paperless", 8000),
        ("uptime-kuma", "louislam/uptime-kuma:1", "uptime-kuma", 3001), ("cloudflared", "cloudflare/cloudflared:latest", "tunnel", None)]


def mac(group: int, n: int) -> str:
    return f"0C:00:{group:02X}:00:00:{n:02X}"


def ok(data) -> httpx.Response:
    return httpx.Response(200, json=data)


def lan(n: int) -> str:
    return f"10.10.0.{n}"


# ---- what each made-up system answers
ROUTER = {
    "/api/interfaces/overview/interfaces_info": {"rows": [
        {"identifier": "wan", "description": "WAN", "device": "igc0", "addr4": "203.0.113.24/24", "status": "up", "media": "1000baseT <full-duplex>"},
        {"identifier": "lan", "description": "Servers", "device": "igc1", "addr4": "10.10.0.1/24", "status": "up", "media": "2500Base-T <full-duplex>"},
        {"identifier": "opt1", "description": "Home", "device": "igc2", "addr4": "10.10.20.1/24", "status": "up", "media": "1000baseT <full-duplex>"},
        {"identifier": "opt2", "description": "Smart home", "device": "igc3", "addr4": "10.10.30.1/24", "status": "up", "media": "1000baseT <full-duplex>"}]},
    "/api/routes/gateway/status": {"items": [{"name": "WAN_GW", "address": "203.0.113.1", "delay": "6.1 ms", "status_translated": "Online"}]},
    "/api/dnsmasq/leases/search": {"rows": [{"hwaddr": mac(g, n), "hostname": name} for g, group in ((20, HOME), (30, IOT))
                                            for name, (n, *_) in group.items()]},
    "/api/diagnostics/interface/get_arp": [
        {"mac": mac(g, n), "ip": f"10.10.{g}.{n}", "intf": dev, "manufacturer": maker}
        for g, group, dev in ((20, HOME, "igc2"), (30, IOT, "igc3")) for n, maker, _ in group.values()],
    "/api/diagnostics/system/system_information": {"name": "router", "versions": ["OPNsense 26.7-amd64"]},
}
PVE = {
    "/access/permissions": {"/": {"Sys.Audit": 1}},
    "/cluster/resources": [{"type": "node", "node": "pve1", "status": "online"}] + [
        {"type": t, "vmid": v, "name": n, "node": "pve1", "status": "running"} for n, (t, v) in GUESTS.items()],
    "/nodes/pve1/network": [{"iface": "eno1", "type": "eth"}, {"iface": "eno2", "type": "eth"},
                            {"iface": "vmbr0", "type": "bridge", "address": lan(10), "bridge_ports": "eno1"}],
    "/nodes/pve1/status": {"cpuinfo": {"model": "Example CPU", "cpus": 8}, "memory": {"total": 32 * 2**30}, "pveversion": "pve-manager/9.1/x"},
} | {f"/nodes/pve1/{t}/{v}/config": {"net0": f"name=eth0,bridge=vmbr0,hwaddr={mac(0, SERVERS[n][0])},ip=dhcp"} for n, (t, v) in GUESTS.items()}
ACCOUNT, TUNNEL = "a" * 32, "11111111-2222-4333-8444-555555555555"
CF = {
    "/accounts": [{"id": ACCOUNT, "name": "Home"}],
    f"/accounts/{ACCOUNT}/cfd_tunnel": [{"id": TUNNEL, "name": "home", "status": "healthy", "config_src": "cloudflare", "connections": [{"client_id": "x"}]}],
    f"/accounts/{ACCOUNT}/cfd_tunnel/{TUNNEL}/configurations": {"config": {"ingress": [
        {"hostname": "photos.example.com", "service": f"http://{lan(31)}:2283"}, {"hostname": "vault.example.com", "service": f"http://{lan(31)}:8081"},
        {"hostname": "home.example.com", "service": f"http://{lan(32)}:8123"}, {"hostname": "cloud.example.com", "service": f"https://{lan(35)}:443"}]}},
    f"/accounts/{ACCOUNT}/access/apps": [{"type": "self_hosted", "domain": x} for x in ("home.example.com", "photos.example.com")],
    f"/accounts/{ACCOUNT}/teamnet/routes": [], "/zones": [],
}
TAILNET = [
    {"nodeId": "n1", "name": "router.x.ts.net", "hostname": "router", "os": "freebsd", "addresses": ["100.64.0.1"], "connectedToControl": True,
     "enabledRoutes": ["10.10.0.0/24"], "clientConnectivity": {"endpoints": ["10.10.0.1:41641"]}},
    {"nodeId": "n2", "name": "work-laptop.x.ts.net", "hostname": "work-laptop", "os": "macOS", "addresses": ["100.64.0.2"], "connectedToControl": True},
    {"nodeId": "n3", "name": "holiday-phone.x.ts.net", "hostname": "holiday-phone", "os": "iOS", "addresses": ["100.64.0.3"],
     "connectedToControl": False, "lastSeen": (NOW - dt.timedelta(days=2)).isoformat()},
]


def web(r: httpx.Request) -> httpx.Response:
    path = r.url.path
    if path in ROUTER:
        return ok(ROUTER[path])
    if path.startswith("/api2/json") and path[10:] in PVE:
        return ok({"data": PVE[path[10:]]})
    if path.startswith("/client/v4") and path[10:] in CF:
        return ok({"success": True, "result": CF[path[10:]]})
    if path == "/api/v2/oauth/token":
        return ok({"access_token": "t", "scope": "devices:core:read"})
    if path.startswith("/api/v2/tailnet"):
        return ok({"devices": TAILNET})
    if path == "/version":
        return ok({"Version": "28.4.0"})
    if path == "/containers/json":
        return ok([{"Names": ["/" + n], "Image": i, "Labels": {"com.docker.compose.project": g}, "Ports":
                    [{"IP": "0.0.0.0", "PrivatePort": 80, "PublicPort": p, "Type": "tcp"}] if p else []} for n, i, g, p in APPS])
    return httpx.Response(403, json={"success": False})


def disk_station(ip, port, cred):
    out = {f"{SYS}.5.0": b"nas", f"{SYN}.1.1.0": 1, f"{SYN}.1.2.0": 41, f"{SYN}.1.5.1.0": b"DS000+", f"{SYN}.1.5.3.0": b"DSM 7.2", f"{SYN}.1.5.4.0": 2,
           f"{IFX}.1.2": b"eth0", f"{IF}.3.2": 6, f"{IF}.6.2": b"\x0c\x00\x00\x00\x00\x14", f"{IF}.8.2": 1, f"{IFX}.15.2": 1000, f"{IP}.2.{lan(20)}": 2,
           f"{STORE}.3.1": b"/volume1", f"{STORE}.4.1": 65536, f"{STORE}.5.1": 120_000_000, f"{STORE}.6.1": 110_000_000}
    for i in range(4):
        out |= {f"{SYN}.2.1.1.2.{i}": f"Disk {i + 1}".encode(), f"{SYN}.2.1.1.5.{i}": 1}
    return out | {f"{SYN}.3.1.1.2.0": b"Volume 1", f"{SYN}.3.1.1.3.0": 1}


# ---- the made-up network
async def arp(helper, interface, network, rate):
    return [(lan(n), mac(0, n)) for name, (n, *_) in SERVERS.items() if name != "scavenger"]


async def tcp(ips, ports):
    return [OpenPort(lan(n), p) for n, found, *_ in SERVERS.values() for p in found if lan(n) in ips]


async def pages(targets):
    return [WebPage(lan(n), p, f"https://{lan(n)}:{p}/", 200, title, "", "") for n, _, title, _ in SERVERS.values()
            for ip, p in targets if ip == lan(n) and title]


async def names(ips):
    return {lan(n): f"{name}.lan" for name, (n, *_) in SERVERS.items()}


async def nothing(*_):
    return []


def build():
    mock = httpx.MockTransport(web)
    engine = Engine(open_store(f"sqlite:///{DATA / 'scavenger.db'}"))
    vault, setup = Vault(DATA / "keys" / "master.key"), SetupCode(DATA)
    seg = Segment("eth0", lan(5), ipaddress.ip_network("10.10.0.0/24"), gateway=lan(1))
    sc = Scanner(Config(data_dir=DATA, mdns_seconds=0), engine, segments=lambda: [seg], arp=arp, tcp=tcp, mdns=nothing, rdns=names, web=pages,
                 router=lambda run, local: router_sync.sync(engine, vault, run, local, mock),
                 hypervisor=lambda run: hypervisor_sync.sync(engine, vault, run, mock),
                 remotes=(lambda: tailscale.sync(engine, vault, mock), lambda: cloudflare.sync(engine, vault, mock),
                          lambda: docker.sync(engine, mock), lambda: nas.sync(engine, vault, disk_station)))
    m = Monitor(engine)
    app = create_app(sc, setup, vault=vault, opnsense_transport=mock, proxmox_transport=mock, tailscale_transport=mock, cloudflare_transport=mock,
                     docker_transport=mock, nas_reader=disk_station, monitor=m)
    c = TestClient(app, base_url="http://demo.test")

    def send(method, path, body=None):
        r = c.request(method, "/api/v1" + path, json=body)
        assert r.status_code < 300, (path, r.status_code, r.text[:300])
        return r.json()

    send("POST", "/setup", {"code": setup.get_or_create(), "name": "Demo", "username": "demo", "password": "demo-password-123"})
    asyncio.run(sc.run_once())
    send("POST", "/integrations/opnsense", {"url": "https://router.lan", "key": "k" * 40, "secret": "s" * 40})
    send("POST", "/integrations/proxmox", {"url": "https://pve1.lan:8006", "token_id": "monitor@pve!readonly", "secret": "s"})
    send("POST", "/integrations/tailscale", {"client_id": "x", "secret": "y"})
    send("POST", "/integrations/cloudflare", {"token": "t" * 40})
    asyncio.run(sc.run_once())
    asyncio.run(sc.run_once())

    ids = {n["name"]: n["id"] for n in send("GET", "/graph")["nodes"]}
    for group in (HOME, IOT):
        for name, (*_, what) in group.items():
            send("PATCH", f"/devices/{ids[name]}", {"category": what})
    for name, (*_, what) in SERVERS.items():
        if what:
            send("PATCH", f"/devices/{ids.get(name) or ids[lan(5)]}", {"category": what, "name": name})
    ids = {n["name"]: n["id"] for n in send("GET", "/graph")["nodes"]}
    send("POST", "/integrations/docker", {"entity_id": ids["docker"]})
    send("POST", "/integrations/nas", {"entity_id": ids["nas"], "user": "scavenger", "auth": "a" * 10, "privacy": "b" * 10})
    send("POST", f"/tunnels/{TUNNEL}/machine", {"entity_id": ids["docker"]})

    # The design: a switch Scavenger can't see, and what's plugged into it.
    send("POST", "/design/adopt")
    b = send("GET", "/design/board")
    nets = {n["name"]: n for n in b["networks"]}
    for k, (name, x) in enumerate((("Servers", 0), ("Home", 720), ("Smart home", 1440))):
        nets[name] |= {"x": x, "y": 360}
    spots = {n["id"]: 0 for n in b["networks"]}
    middle = {nets["Servers"]["id"], nets["Home"]["id"]}  # the switch and the access point go at the top, in the middle
    b["items"].sort(key=lambda i: (i["name"] not in ("nas", "pve1"), i["name"]))
    for i in b["items"]:
        if i["gateway"]:
            i |= {"x": 800, "y": 140}
            continue
        if i["name"] == "wifi-upstairs":
            i |= {"x": 230, "y": 48}
            continue
        k = spots[i["network"]]
        if k == 0 and i["network"] in middle:
            k = 3  # an empty row under the one at the top
        spots[i["network"]] = k + 1
        i |= {"x": 20 + k % 3 * 210, "y": 48 + k // 3 * 74}
        i["name"] = i["name"][:60]
    b["items"] = [{k: v for k, v in i.items() if k in ("id", "name", "category", "network", "x", "y")} for i in b["items"]]
    b["items"] += [{"id": "new:switch-1", "name": "Rack switch", "category": "switch", "network": nets["Servers"]["id"], "status": "have",
                    "x": 230, "y": 48}]
    b["internet"] = {"x": 800, "y": 0}
    b["networks"].append({"id": "new:guests-1", "name": "Guests", "vlan": 40, "role": "guest", "x": 720, "y": 780})
    links = [x for x in b["links"] if nets["Servers"]["id"] not in x]
    b["links"] = links + [["new:switch-1", ids["router"]], ["new:switch-1", ids["nas"]], ["new:switch-1", ids["pve1"], 2500],
                          [ids["wifi-upstairs"], ids["office-desktop"], 1000]]
    for n in b["networks"]:
        n["name"] = (n["name"] or "")[:60]
    send("PUT", "/design/board", {k: b[k] for k in ("version", "networks", "items", "links", "internet")})
    send("PUT", "/design/ports/new:switch-1", {"count": 8, "ports": {"1": ids["router"], "2": ids["pve1"], "3": ids["nas"]}, "speeds": {"2": 2500, "3": 1000}})
    b = send("GET", "/design/board")
    b["links"] = [x for x in b["links"] if x[:2] != [ids["wifi-upstairs"], ids["office-desktop"]]] + [[ids["wifi-upstairs"], ids["router"], 1000]]
    for i in b["items"]:
        i["name"] = i["name"][:60]
    body = {k: b[k] for k in ("version", "networks", "links", "internet", "ports")}
    body["items"] = [{k: v for k, v in i.items() if k in ("id", "name", "category", "network", "x", "y", "status")} for i in b["items"]]
    send("PUT", "/design/board", body)

    # A few days of pings, and some speed tests.
    m.set(ping=True, daily=True)
    usual = {"camera-garage": 60, "living-room-tv": 9, "sams-phone": 40, "robins-phone": 55, "kitchen-tablet": 30, "robot-vacuum": 22}
    with engine.sessions.begin() as s:
        for name, eid in ids.items():
            base = usual.get(name) or (0.4 if name in SERVERS else random.uniform(2, 9))
            for i in range(1, 96 * 4):
                got = sum(random.random() > 0.11 for _ in range(9)) if name == "camera-garage" else 9
                evening = 1 + 0.5 * (16 < (NOW - dt.timedelta(minutes=15 * i)).hour < 22)
                s.add(PingBucket(entity_id=eid, at=bucket(NOW - dt.timedelta(minutes=15 * i)), sent=9, got=got,
                                 total_ms=got * base * evening * random.uniform(0.8, 1.25), worst_ms=base * 2))
        for i in range(1, 22):
            s.add(SpeedTest(kind="internet", at=NOW - dt.timedelta(days=i - 0.8), down=random.uniform(870, 940), up=random.uniform(340, 380), ping=6))
        for name, down, up, hours in (("office-desktop", 941, 936, 2), ("family-laptop", 412, 388, 3), ("sams-phone", 287, 241, 26)):
            s.add(SpeedTest(kind="device", entity_id=ids[name], at=NOW - dt.timedelta(hours=hours), down=down, up=up, ping=3))
    return app, send


if __name__ == "__main__":
    uvicorn.run(build()[0], host="0.0.0.0", port=8090, log_level="warning")  # noqa: S104
