"""'Design how you want it': adopt the current network, roles and rules, and the differences from reality."""

import asyncio

import pytest
from fastapi.testclient import TestClient

from scavenger.api import create_app
from scavenger.auth import SetupCode
from tests.test_api import PASSWORD
from tests.test_discovery import SEG, FakeNet, make_scanner


@pytest.fixture
def env(tmp_path):
    net = FakeNet()
    sc = make_scanner(net)
    asyncio.run(sc.run_once())
    setup = SetupCode(tmp_path)
    c = TestClient(create_app(sc, setup, web_dir=tmp_path / "noweb"), base_url="http://scavenger.test")
    c.post("/api/v1/setup", json={"code": setup.get_or_create(), "name": "A", "username": "a", "password": PASSWORD})
    return c, sc, net


def keys(c):
    return {f["key"].split(":")[0] + ":" + f["state"] for f in c.get("/api/v1/home").json()["design"]["findings"]}


def test_start_by_adopting_the_current_network(env):
    c, _, _ = env
    home = c.get("/api/v1/home").json()
    assert home["design"] == {"exists": False}
    assert next(s for s in home["next_steps"] if s["id"] == "design")["available"] is True
    d = c.post("/api/v1/design/adopt").json()
    assert d["exists"] and d["version"] == 1 and d["devices"] == 4
    assert all(r["enabled"] for r in d["rules"])
    states = {f["state"] for f in d["findings"]}
    assert "missing" not in states and "unexpected" not in states  # reality matches the fresh design
    assert any(f["key"] == "rule:cameras-own-network" for f in d["findings"])  # camera next to the hypervisor
    assert any(f["key"] == "rule:smart-off-servers" and f["state"] == "unknown" for f in d["findings"])
    assert "design" not in [s["id"] for s in c.get("/api/v1/home").json()["next_steps"]]


def test_roles_and_rules_change_the_findings_and_keep_history(env):
    c, _, _ = env
    c.post("/api/v1/design/adopt")
    d = c.patch("/api/v1/design", json={"roles": {SEG.scope_id: "servers"}}).json()
    assert d["version"] == 2 and d["networks"][0]["role"] == "servers"
    smart = next(f for f in d["findings"] if f["key"] == "rule:smart-off-servers")
    assert smart["state"] == "rule" and len(smart["entities"]) == 1  # the camera
    d = c.patch("/api/v1/design", json={"rules": {"cameras-own-network": False, "smart-off-servers": False}}).json()
    assert not [f for f in d["findings"] if f["key"].startswith("rule:")]
    assert [h["version"] for h in d["history"]][:3] == [3, 2, 1]
    assert c.patch("/api/v1/design", json={"roles": {SEG.scope_id: "spaceship"}}).status_code == 422


def test_new_device_is_unexpected_until_added(env):
    c, sc, net = env
    c.post("/api/v1/design/adopt")
    net.hosts["10.20.0.77"] = "0C:99:88:00:00:77"
    asyncio.run(sc.run_once())
    f = next(f for f in c.get("/api/v1/home").json()["design"]["findings"] if f["state"] == "unexpected")
    assert f["actions"] == ["add", "ignore"]
    d = c.post("/api/v1/design/act", json={"key": f["key"], "action": "add"}).json()
    assert not [x for x in d["findings"] if x["state"] == "unexpected"] and d["devices"] == 5


def test_missing_only_after_successful_scans_and_can_be_removed_or_ignored(env):
    c, sc, net = env
    c.post("/api/v1/design/adopt")
    del net.hosts["10.20.0.30"]  # the camera goes away
    asyncio.run(sc.run_once())
    assert "missing:missing" not in keys(c)  # one missed scan isn't "missing"
    for _ in range(3):
        asyncio.run(sc.run_once())
    missing = [f for f in c.get("/api/v1/home").json()["design"]["findings"] if f["state"] == "missing"]
    assert len(missing) == 1 and missing[0]["actions"] == ["remove", "ignore"]
    c.post("/api/v1/design/act", json={"key": missing[0]["key"], "action": "ignore"})
    assert not [f for f in c.get("/api/v1/home").json()["design"]["findings"] if f["state"] == "missing"]


def test_switch_ports_are_stored_in_the_design(env):
    c, _, _ = env
    c.post("/api/v1/design/adopt")
    nodes = c.get("/api/v1/graph").json()["nodes"]
    switch, pve = nodes[0]["id"], next(n["id"] for n in nodes if n["name"] == "pve1")
    r = c.put(f"/api/v1/design/ports/{switch}", json={"count": 5, "ports": {"2": pve, "3": "not-a-device", "9": pve}})
    assert r.status_code == 200
    detail = c.get(f"/api/v1/devices/{switch}").json()
    assert detail["design"]["ports"] == {"count": 5, "ports": {"2": pve}}  # unknown devices and ports dropped
    assert c.get(f"/api/v1/devices/{pve}").json()["design"]["expect"] == "present"


def test_a_device_can_be_allowed_to_be_offline(env):
    c, sc, net = env
    c.post("/api/v1/design/adopt")
    cam = next(n["id"] for n in c.get("/api/v1/graph").json()["nodes"] if n["name"] == "10.20.0.30")
    c.post(f"/api/v1/design/devices/{cam}", json={"expect": "offline_ok"})
    del net.hosts["10.20.0.30"]
    for _ in range(4):
        asyncio.run(sc.run_once())
    assert not [f for f in c.get("/api/v1/home").json()["design"]["findings"] if f["state"] == "missing"]
