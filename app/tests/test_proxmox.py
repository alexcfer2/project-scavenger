"""Connecting Proxmox: token check, encrypted storage, and VMs/containers placed on their host."""

import asyncio

import httpx
import pytest
from fastapi.testclient import TestClient

from scavenger.api import create_app
from scavenger.auth import SetupCode
from scavenger.discovery.scan import Scanner
from scavenger.integrations import hypervisor_sync, proxmox
from scavenger.model.graph import build_graph
from scavenger.vault import Vault
from tests.test_api import PASSWORD
from tests.test_discovery import SEG, FakeNet

TOKEN, SECRET = "monitor@pve!readonly", "1111-2222-3333"

API = {
    "/api2/json/access/permissions": {"/": {"VM.Audit": 1, "Sys.Audit": 1}},
    "/api2/json/cluster/resources": [
        {"type": "node", "node": "pve1", "status": "online"},
        {"type": "lxc", "vmid": 105, "name": "immich", "node": "pve1", "status": "running"},
        {"type": "qemu", "vmid": 200, "name": "win11", "node": "pve1", "status": "stopped"},
        {"type": "qemu", "vmid": 900, "name": "tmpl", "node": "pve1", "status": "stopped", "template": 1},
        {"type": "storage", "storage": "local", "node": "pve1"}],
    "/api2/json/nodes/pve1/network": [{"iface": "vmbr0", "type": "bridge", "address": "10.20.0.10"}],
    "/api2/json/nodes/pve1/status": {"cpuinfo": {"model": "Example CPU", "cpus": 4},
                                     "memory": {"total": 16 * 2**30}, "pveversion": "pve-manager/8.4.1/abc"},
    "/api2/json/nodes/pve1/lxc/105/config": {"hostname": "immich",
                                             "net0": "name=eth0,bridge=vmbr0,hwaddr=BC:24:11:00:00:50,ip=dhcp"},
    "/api2/json/nodes/pve1/qemu/200/config": {"net0": "virtio=BC:24:11:00:02:00,bridge=vmbr0,tag=30"},
}


def fake_proxmox(request: httpx.Request) -> httpx.Response:
    if request.headers.get("authorization") != f"PVEAPIToken={TOKEN}={SECRET}":
        return httpx.Response(401)
    assert request.method == "GET"  # read-only, always
    body = API.get(request.url.path)
    return httpx.Response(200, json={"data": body}) if body is not None else httpx.Response(404)


@pytest.fixture
def env(tmp_path):
    net = FakeNet()
    net.hosts["10.20.0.50"] = "BC:24:11:00:00:50"  # the immich container, seen on the network by its MAC
    transport = httpx.MockTransport(fake_proxmox)
    vault = Vault(tmp_path / "master.key")
    from scavenger.config import Config
    from scavenger.model.engine import Engine
    from scavenger.model.store import open_store
    engine = Engine(open_store())
    sc = Scanner(Config(mdns_seconds=1), engine, segments=lambda: [SEG], arp=net.arp, tcp=net.tcp, mdns=net.mdns,
                 rdns=net.rdns, web=net.web, hypervisor=lambda run: hypervisor_sync.sync(engine, vault, run, transport))
    asyncio.run(sc.run_once())
    setup = SetupCode(tmp_path)
    c = TestClient(create_app(sc, setup, web_dir=tmp_path / "noweb", vault=vault, proxmox_transport=transport),
                   base_url="http://scavenger.test")
    c.post("/api/v1/setup", json={"code": setup.get_or_create(), "name": "A", "username": "a", "password": PASSWORD})
    return c, sc


def test_token_id_format_is_checked():
    assert proxmox.check_token_id(" monitor@pve!readonly ") == TOKEN
    with pytest.raises(proxmox.ProxmoxError):
        proxmox.check_token_id("scavenger")


def test_nic_config_is_parsed():
    nics = proxmox.parse_nics({"net0": "virtio=bc:24:11:00:02:00,bridge=vmbr0,tag=30", "memory": "2048",
                               "net1": "name=eth1,bridge=vmbr1,hwaddr=BC:24:11:00:00:51,ip=10.0.0.5/24"})
    assert {n["id"]: (n["mac"], n["bridge"], n["vlan"], n["ip"]) for n in nics} == {
        "net0": ("BC:24:11:00:02:00", "vmbr0", 30, None), "net1": ("BC:24:11:00:00:51", "vmbr1", None, "10.0.0.5")}


def test_wrong_token_is_explained(env):
    c, _ = env
    r = c.post("/api/v1/integrations/proxmox", json={"url": "https://pve.test:8006", "token_id": TOKEN, "secret": "no"})
    assert r.status_code == 400 and "didn't accept the token" in r.json()["detail"]


def test_connect_places_guests_on_their_host(env):
    c, sc = env
    steps = [s["id"] for s in c.get("/api/v1/home").json()["next_steps"]]
    assert "connect-proxmox" in steps
    r = c.post("/api/v1/integrations/proxmox", json={"url": "https://pve.test:8006", "token_id": TOKEN,
                                                     "secret": SECRET})
    assert r.status_code == 200, r.text
    assert SECRET not in r.text
    asyncio.run(sc.run_once())  # the next scan includes Proxmox
    st = c.get("/api/v1/integrations/proxmox").json()
    h = st["hosts"][0]
    assert st["connected"] and h["nodes"] == ["pve1"] and h["guests"] == 2 and h["running"] == 1
    with sc.engine.sessions.begin() as s:
        nodes = build_graph(s)["nodes"]
    hosts = [n for n in nodes if n["category"] == "hypervisor"]
    assert len(hosts) == 1 and hosts[0]["name"] == "pve1"  # Proxmox's node and the scanned device are one
    immich = next(n for n in nodes if n["name"] == "immich")  # the scanned 10.20.0.50, now known by name
    assert immich["type"] == "guest" and immich["networks"] == [SEG.scope_id]
    assert immich["host"] == {"id": hosts[0]["id"], "name": "pve1", "kind": "LXC", "vmid": 105, "status": "running"}
    detail = c.get(f"/api/v1/devices/{hosts[0]['id']}").json()
    assert [(g["name"], g["status"]) for g in detail["guests"]] == [("immich", "running"), ("win11", "stopped")]
    assert detail["hardware"] == {"system": {"product": "Proxmox VE", "cpu": "Example CPU", "cores": 4,
                                             "memory_gb": 16.0, "version": "8.4.1"}}
    assert "connect-proxmox" not in [s["id"] for s in c.get("/api/v1/home").json()["next_steps"]]


def test_a_token_without_permissions_is_explained(env, monkeypatch):
    c, _ = env
    monkeypatch.setitem(API, "/api2/json/access/permissions", {})
    r = c.post("/api/v1/integrations/proxmox", json={"url": "https://pve.test:8006", "token_id": TOKEN,
                                                     "secret": SECRET})
    assert r.status_code == 400 and "no permissions" in r.json()["detail"]


def test_a_node_first_seen_without_its_network_still_merges_with_the_scanned_device(env, monkeypatch):
    c, sc = env
    monkeypatch.setitem(API, "/api2/json/nodes/pve1/network", None)  # first sync: network not readable yet
    c.post("/api/v1/integrations/proxmox", json={"url": "https://pve.test:8006", "token_id": TOKEN, "secret": SECRET})
    asyncio.run(sc.run_once())
    with sc.engine.sessions.begin() as s:
        assert len([n for n in build_graph(s)["nodes"] if n["category"] == "hypervisor"]) == 2  # not matched yet
    monkeypatch.setitem(API, "/api2/json/nodes/pve1/network", [{"iface": "vmbr0", "address": "10.20.0.10"}])
    asyncio.run(sc.run_once())
    with sc.engine.sessions.begin() as s:
        hosts = [n for n in build_graph(s)["nodes"] if n["category"] == "hypervisor"]
    assert len(hosts) == 1 and hosts[0]["presence"] == "present"


def two(request: httpx.Request) -> httpx.Response:
    """A second, unrelated Proxmox at pve2.test, whose numbers are the same as the first's."""
    if request.url.host != "pve2.test":
        return fake_proxmox(request)
    other = {
        "/api2/json/access/permissions": {"/": {"Sys.Audit": 1}},
        "/api2/json/cluster/resources": [
            {"type": "node", "node": "pve1", "status": "online"},
            {"type": "lxc", "vmid": 105, "name": "payroll", "node": "pve1", "status": "running"}],
        "/api2/json/nodes/pve1/network": [{"iface": "vmbr0", "type": "bridge", "address": "10.20.0.60"}],
        "/api2/json/nodes/pve1/lxc/105/config": {"net0": "name=eth0,bridge=vmbr0,hwaddr=BC:24:11:00:00:61,ip=dhcp"},
    }.get(request.url.path)
    return httpx.Response(200, json={"data": other}) if other is not None else httpx.Response(404)


@pytest.fixture
def both(tmp_path):
    net = FakeNet()
    net.hosts |= {"10.20.0.50": "BC:24:11:00:00:50",
                  "10.20.0.60": "0C:11:22:00:00:60", "10.20.0.61": "BC:24:11:00:00:61"}
    net.ports["10.20.0.60"] = [22, 8006]
    from scavenger.config import Config
    from scavenger.model.engine import Engine
    from scavenger.model.store import open_store
    transport, vault, engine = httpx.MockTransport(two), Vault(tmp_path / "k"), Engine(open_store())
    sc = Scanner(Config(mdns_seconds=1), engine, segments=lambda: [SEG], arp=net.arp, tcp=net.tcp, mdns=net.mdns,
                 rdns=net.rdns, web=net.web, hypervisor=lambda run: hypervisor_sync.sync(engine, vault, run, transport))
    asyncio.run(sc.run_once())
    setup = SetupCode(tmp_path)
    c = TestClient(create_app(sc, setup, web_dir=tmp_path / "noweb", vault=vault, proxmox_transport=transport),
                   base_url="http://scavenger.test")
    c.post("/api/v1/setup", json={"code": setup.get_or_create(), "name": "A", "username": "a", "password": PASSWORD})
    c.sc = sc
    return c


def add(c, host):
    return c.post("/api/v1/integrations/proxmox", json={"url": f"https://{host}.test:8006", "token_id": TOKEN,
                                                        "secret": SECRET})


def test_two_unrelated_proxmoxes_with_the_same_names_and_numbers(both):
    c = both
    assert add(c, "pve").status_code == 200
    assert len(c.get("/api/v1/integrations/proxmox").json()["suggested"]) == 2
    assert len(add(c, "pve2").json()["hosts"]) == 2 and len(add(c, "pve2").json()["hosts"]) == 2
    asyncio.run(c.sc.run_once())
    nodes = {n["name"]: n for n in c.get("/api/v1/graph").json()["nodes"]}
    immich, payroll = nodes["immich"], nodes["payroll"]  # both are number 105
    assert immich["id"] != payroll["id"] and immich["host"]["id"] != payroll["host"]["id"]
    assert len([n for n in c.get("/api/v1/graph").json()["nodes"] if n["category"] == "hypervisor"]) == 2

    def guests(n):
        return {g["name"] for g in c.get(f"/api/v1/devices/{n['host']['id']}").json()["guests"]}
    assert guests(immich) == {"immich", "win11"} and guests(payroll) == {"payroll"}
    st = c.get("/api/v1/integrations/proxmox").json()
    assert st["suggested"] == [] and {h["guests"] for h in st["hosts"]} == {1, 2}
    assert c.get("/api/v1/home").json()["connections"]["proxmox"]["count"] == 2
    second = next(h["id"] for h in st["hosts"] if h["id"] != "main")
    assert c.post(f"/api/v1/integrations/proxmox/{second}/check").status_code == 200
    left = c.delete(f"/api/v1/integrations/proxmox/{second}").json()["hosts"]
    assert [h["id"] for h in left] == ["main"]
    assert c.post("/api/v1/integrations/proxmox/nope/check").status_code == 404


def test_ones_trouble_does_not_hide_the_other(both, monkeypatch):
    c = both
    add(c, "pve")
    add(c, "pve2")
    real = hypervisor_sync._sync_one

    def broken(engine, vault, run, kind, transport=None):
        if kind == "proxmox":
            raise RuntimeError("boom")
        return real(engine, vault, run, kind, transport)
    monkeypatch.setattr(hypervisor_sync, "_sync_one", broken)
    asyncio.run(c.sc.run_once())
    assert "payroll" in {n["name"] for n in c.get("/api/v1/graph").json()["nodes"]}


def test_a_second_server_of_a_connected_cluster_is_explained(env, monkeypatch):
    c, sc = env
    monkeypatch.setitem(API, "/api2/json/cluster/status", [{"type": "cluster", "name": "home"},
                                                             {"type": "node", "name": "pve1"}])
    assert add(c, "pve").status_code == 200
    r = add(c, "pve-other")
    assert r.status_code == 400 and "cluster home" in r.json()["detail"]
    asyncio.run(sc.run_once())
    # the same after a scan; and connecting the very same one again is fine
    assert add(c, "pve-other").status_code == 400 and add(c, "pve").status_code == 200
