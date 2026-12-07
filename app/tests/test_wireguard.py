"""WireGuard: both status formats, little kept, and unused keys pointed out."""

import asyncio
import datetime as dt
import json

import httpx
import pytest
from fastapi.testclient import TestClient

from scavenger.api import create_app
from scavenger.auth import SetupCode
from scavenger.integrations import wireguard
from scavenger.model.insights import next_steps
from scavenger.vault import Vault
from tests.test_api import PASSWORD
from tests.test_discovery import FakeNet, make_scanner

NOW = dt.datetime.now(dt.UTC)
KEY = "2S7mA0vEMethCNQrJpJKE81/JmhgtB+tHHLYQhgM6kk="


def exporter(age=60):
    t = int(NOW.timestamp()) - age
    return f"""# TYPE wireguard_latest_handshake_seconds gauge
wireguard_sent_bytes_total{{interface="wg0",public_key="{KEY}",allowed_ips="10.70.0.2/32"}} 5
wireguard_latest_handshake_seconds{{interface="wg0",public_key="{KEY}",allowed_ips="10.70.0.2/32,10.71.0.0/24"}} {t}
wireguard_latest_handshake_seconds{{interface="wg0",public_key="other=",allowed_ips="10.70.0.3/32"}} 0
"""


WGEASY = """wireguard_configured_peers{interface="wg0"} 3
wireguard_latest_handshake_seconds{interface="wg0",enabled="true",ipv4Address="10.8.0.2",ipv6Address="fd::2",name="My \\"phone\\""} 42.5
wireguard_latest_handshake_seconds{interface="wg0",enabled="true",ipv4Address="10.8.0.3",ipv6Address="fd::3",name="tablet"} 0
wireguard_latest_handshake_seconds{interface="wg0",enabled="false",ipv4Address="10.8.0.4",ipv6Address="fd::4",name="off"} 0
wireguard_peer_endpoint_info{interface="wg0",name="tablet",endpoint="203.0.113.9:5555"} 1
"""  # noqa: E501


class Fake:
    def __init__(self):
        self.text, self.code, self.calls = exporter(), 200, []

    def __call__(self, r):
        assert r.method == "GET"
        self.calls.append((r.url.host, r.url.port, r.url.path, r.headers.get("authorization")))
        return httpx.Response(self.code, text=self.text)


@pytest.fixture
def env(tmp_path):
    sc = make_scanner(FakeNet())
    asyncio.run(sc.run_once())
    setup, fake = SetupCode(tmp_path), Fake()
    c = TestClient(create_app(sc, setup, web_dir=tmp_path / "noweb", vault=Vault(tmp_path / "k"),
                              wireguard_transport=httpx.MockTransport(fake)), base_url="http://scavenger.test")
    c.post("/api/v1/setup", json={"code": setup.get_or_create(), "name": "A", "username": "a", "password": PASSWORD})
    c.fake, c.sc = fake, sc
    c.box = next(n["id"] for n in c.get("/api/v1/graph").json()["nodes"] if n["name"] == "pve1")
    return c


def connect(c, source="exporter", password=""):
    return c.post("/api/v1/integrations/wireguard", json={"entity_id": c.box, "source": source, "password": password})


def test_the_exporters_status():
    a, b = wireguard.parse(exporter(), NOW)
    assert (a["address"], a["routes"], b["address"], b["seen"]) == ("10.70.0.2", ["10.71.0.0/24"], "10.70.0.3", None)
    assert NOW - dt.datetime.fromisoformat(a["seen"]) < dt.timedelta(minutes=2)


def test_wg_easys_status_counts_seconds_ago():
    a, b = wireguard.parse(WGEASY, NOW)  # the switched-off one isn't listed
    assert (a["name"], a["address"], b["name"], b["seen"]) == ('My "phone"', "10.8.0.2", "tablet", None)
    assert dt.datetime.fromisoformat(a["seen"]) == NOW - dt.timedelta(seconds=42.5)


def test_connecting_and_naming(env):
    r = connect(env)
    assert r.status_code == 200, r.text
    assert env.fake.calls == [("10.20.0.10", 9586, "/metrics", None)]
    box = env.get("/api/v1/home").json()["vpn"][0]
    assert box["machine"]["name"] == "pve1" and [(p["name"], p["online"]) for p in box["peers"]] == [
        ("10.70.0.2", True), ("10.70.0.3", False)]
    _, host, pid = box["peers"][0]["id"].split(":")
    path = f"/api/v1/integrations/wireguard/{host}/peers/"
    assert env.post(path + pid, json={"name": "Laptop", "home": env.box}).status_code == 200
    assert env.post(path + "nope", json={"name": "x"}).status_code == 404
    connect(env)  # again: what you said is kept
    peer = env.get("/api/v1/home").json()["vpn"][0]["peers"][0]
    assert peer["name"] == "Laptop" and peer["home"]["name"] == "pve1"
    assert env.get("/api/v1/home").json()["connections"]["wg"]["count"] == 1
    assert env.delete(f"/api/v1/integrations/wireguard/{host}").json() == {"hosts": []}


def test_little_is_kept(env):
    env.fake.text = exporter() + WGEASY
    connect(env, "wgeasy", "status-secret")
    assert env.fake.calls == [("10.20.0.10", 51821, "/metrics/prometheus", "Bearer status-secret")]
    with env.sc.engine.sessions() as s:
        row = wireguard.rows(s)[0]
        kept = json.dumps(row.state) + row.secret
    for private in (KEY, "203.0.113.9", "status-secret"):
        assert private not in kept


def test_failures_are_explained_and_the_last_list_kept(env):
    connect(env)
    for code, text, source, said in ((401, "", "wgeasy", "password"), (400, "", "wgeasy", "switched off"),
                                     (200, "<html>", "exporter", "isn't WireGuard")):
        env.fake.code, env.fake.text = code, text
        assert said in connect(env, source).json()["detail"]
    h = env.post("/api/v1/integrations/wireguard/check").json()["hosts"][0]
    assert h["error"] and h["peers"] == 2


def test_unused_keys_can_be_pointed_out_and_hidden_until_they_change(env):
    def titles():
        return [i["title"] for i in env.get("/api/v1/home").json()["insights"]]
    connect(env)
    assert "1 WireGuard device not used for 3 months or more" in titles()
    i = next(i for i in env.get("/api/v1/home").json()["insights"] if i["rule"] == "wireguard-unused")
    env.post("/api/v1/insights/dismiss", json={"rule": i["rule"], "state": i["dismiss"]})
    assert not any("WireGuard" in t for t in titles())
    assert env.get("/api/v1/home").json()["dismissed"] == 1
    env.fake.text = exporter(age=100 * 86400)  # now two: that's news
    env.post("/api/v1/integrations/wireguard/check")
    assert "2 WireGuard devices not used for 3 months or more" in titles()
    env.post("/api/v1/insights/dismiss", json={"rule": i["rule"], "state": "x"})
    env.post("/api/v1/insights/restore")
    assert env.get("/api/v1/home").json()["dismissed"] == 0


def test_the_helper_gets_no_more_than_it_needs(env):
    cmd = env.get(f"/api/v1/integrations/wireguard/setup/{env.box}").json()["command"]
    assert "--cap-drop ALL --cap-add NET_ADMIN" in cmd and "-l 10.20.0.10" in cmd
    for word in ("privileged", "-v ", "0.0.0.0"):
        assert word not in cmd


def test_suggested_only_when_used():
    ids = [s["id"] for s in next_steps({"nodes": []}, {"docker:x"}, False, True)]
    assert "connect-wireguard" in ids
    assert "connect-wireguard" not in [s["id"] for s in next_steps({"nodes": []}, {"wg:x"}, False, True)]


def test_everything_needs_a_login(env):
    env.cookies.clear()
    for m, p in (("GET", "integrations/wireguard"), ("POST", "integrations/wireguard"), ("POST", "insights/dismiss"),
                 ("POST", "integrations/wireguard/check"), ("GET", "integrations/wireguard/setup/x"),
                 ("POST", "integrations/wireguard/a/peers/b"), ("DELETE", "integrations/wireguard/x"),
                 ("POST", "insights/restore")):
        assert env.request(m, "/api/v1/" + p, json={}).status_code == 401
