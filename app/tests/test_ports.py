"""Physical network ports: which ones exist, and which network each is on."""

import asyncio

from scavenger.integrations.proxmox import physical_nics
from scavenger.model.engine import Engine
from scavenger.model.insights import network_ports
from scavenger.model.store import Integration, open_store
from tests.test_discovery import SEG
from tests.test_proxmox import API, SECRET, TOKEN, env  # noqa: F401


def test_real_ports_are_told_apart_from_bridges_and_bonds():
    found = physical_nics([
        {"iface": "enp1s0", "type": "eth"}, {"iface": "enp2s0", "type": "eth"}, {"iface": "enp3s0", "type": "eth"},
        {"iface": "enp4s0", "type": "eth", "address": "10.9.0.1"},
        {"iface": "bond0", "type": "bond", "slaves": "enp1s0 enp2s0"},
        {"iface": "vmbr0", "type": "bridge", "bridge_ports": "bond0", "address": "10.20.0.10"}, "junk", {}])
    assert [(n["nic"], n["used"], n["addresses"]) for n in found] == [
        ("enp1s0", True, ["10.20.0.10"]), ("enp2s0", True, ["10.20.0.10"]), ("enp3s0", False, []),
        ("enp4s0", True, ["10.9.0.1"])]


def test_bridges_that_point_at_each_other_do_not_loop():
    assert physical_nics([{"iface": "e0", "type": "eth"}, {"iface": "a", "bridge_ports": "e0 b"},
                          {"iface": "b", "slaves": "a"}])[0]["used"]


def test_a_proxmox_machines_ports_are_on_the_map(env, monkeypatch):  # noqa: F811
    c, sc = env
    path = "/api2/json/nodes/pve1/network"
    monkeypatch.setitem(API, path, [{"iface": "enp1s0", "type": "eth"}, {"iface": "enp2s0", "type": "eth"},
                                    {"iface": "vmbr0", "type": "bridge", "address": "10.20.0.10",
                                     "bridge_ports": "enp1s0"}])
    c.post("/api/v1/integrations/proxmox", json={"url": "https://pve.test:8006", "token_id": TOKEN, "secret": SECRET})
    asyncio.run(sc.run_once())
    home = c.get("/api/v1/home").json()
    pve = next(n["id"] for n in home["graph"]["nodes"] if n["name"] == "pve1")
    assert home["nics"][pve] == [{"nic": "enp1s0", "wan": False, "used": True, "scopes": [SEG.scope_id]},
                                 {"nic": "enp2s0", "wan": False, "used": False, "scopes": []}]


def test_the_routers_ports_by_network():
    sessions = open_store()
    Engine(sessions)
    with sessions.begin() as s:
        s.add(Integration(kind="opnsense", url="https://router.lan", secret="x", state={
            "wan": {"interface": "igc0"}, "networks": [
                {"scope": "r:10.1.0.0/24", "subnet": "10.1.0.0/24", "name": "LAN", "interface": "igc1"},
                {"scope": "r:10.2.0.0/24", "subnet": "10.2.0.0/24", "name": "IoT", "interface": "igc1"}]}))
        s.flush()
        ports = network_ports(s, {"nodes": [{"id": "gw", "gateway": True}]})
        assert ports == {"gw": [{"nic": "igc0", "wan": True, "scopes": [], "used": True},
                                {"nic": "igc1", "wan": False, "scopes": ["r:10.1.0.0/24", "r:10.2.0.0/24"],
                                 "used": True}]}
        assert network_ports(s, {"nodes": []}) == {}
