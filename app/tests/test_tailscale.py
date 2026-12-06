"""Tailscale: read-only credentials only, little stored, and every device on the map exactly once."""

import asyncio
import datetime as dt
import json

import httpx
import pytest
from fastapi.testclient import TestClient

from scavenger.api import create_app
from scavenger.auth import SetupCode
from scavenger.integrations import tailscale
from scavenger.model import remote
from scavenger.model.graph import build_graph
from scavenger.model.insights import network_details, next_steps
from scavenger.model.store import Integration
from scavenger.vault import Vault
from tests.test_api import PASSWORD
from tests.test_discovery import FakeNet, make_scanner

ID, SECRET = "kClient", "tskey-client-example"


def ago(**kw):
    return (dt.datetime.now(dt.UTC) - dt.timedelta(**kw)).isoformat()


def devices():
    return [
        {"nodeId": "n1", "name": "router.example.ts.net", "hostname": "router", "os": "freebsd",
         "user": "someone@example.com", "addresses": ["100.64.0.1", "fd7a::1"], "connectedToControl": True,
         "expires": ago(days=-5, hours=-1), "enabledRoutes": ["10.20.0.0/24", "0.0.0.0/0"],
         "clientConnectivity": {"endpoints": ["10.20.0.1:41641", "203.0.113.5:41641", "[fd00::1]:41641"]}},
        {"nodeId": "n2", "name": "work-laptop.example.ts.net", "hostname": "work-laptop", "os": "windows",
         "addresses": ["100.64.0.2"], "connectedToControl": False, "lastSeen": ago(days=3),
         "keyExpiryDisabled": True, "expires": ago(days=-1)},
        {"nodeId": "n3", "name": "pve1.example.ts.net", "hostname": "pve1", "os": "linux",
         "addresses": ["100.64.0.3"], "connectedToControl": True},  # right name, no address to confirm it
        {"nodeId": "n4", "name": "hotel-tablet.example.ts.net", "hostname": "hotel-tablet", "os": "android",
         "addresses": ["100.64.0.4"], "connectedToControl": True,
         "clientConnectivity": {"endpoints": ["10.20.0.30:41641"]}},  # same private address as the home camera
    ]


class FakeTailscale:
    def __init__(self):
        self.scope, self.devices, self.calls = "devices:core:read", devices(), []

    def __call__(self, r: httpx.Request) -> httpx.Response:
        self.calls.append((r.method, r.url.host, r.url.path))
        if r.url.path == "/api/v2/oauth/token":
            if f"client_secret={SECRET}" not in r.content.decode():
                return httpx.Response(401)
            return httpx.Response(200, json={"access_token": "tok", "scope": self.scope})
        assert r.method == "GET" and r.headers["authorization"] == "Bearer tok"
        return httpx.Response(200, json={"devices": self.devices})


@pytest.fixture
def env(tmp_path):
    sc = make_scanner(FakeNet())
    asyncio.run(sc.run_once())
    setup, fake = SetupCode(tmp_path), FakeTailscale()
    c = TestClient(create_app(sc, setup, web_dir=tmp_path / "noweb", vault=Vault(tmp_path / "k"),
                              tailscale_transport=httpx.MockTransport(fake)), base_url="http://scavenger.test")
    c.post("/api/v1/setup", json={"code": setup.get_or_create(), "name": "A", "username": "a", "password": PASSWORD})
    return c, sc, fake, Vault(tmp_path / "k")


def connect(c, secret=SECRET):
    return c.post("/api/v1/integrations/tailscale", json={"client_id": ID, "secret": secret})


def names(c):
    r = c.get("/api/v1/home").json()["remote"]
    return {d["name"]: d for d in r["devices"]}, {d["name"]: d for d in r["at_home"].values()}


def test_needs_signing_in(env):
    c, *_ = env
    c.post("/api/v1/logout")
    assert connect(c).status_code == 401
    assert c.post("/api/v1/remote/n1/same", json={}).status_code == 401


def test_wrong_secret_and_unreachable_are_explained(env):
    c, *_ = env
    assert "didn't accept" in connect(c, "nope").json()["detail"]
    assert c.get("/api/v1/integrations/tailscale").json() == {"connected": False}
    assert c.get("/api/v1/home").json()["remote"] is None

    def down(_):
        raise httpx.ConnectError("no route")
    with pytest.raises(tailscale.TailscaleError, match="internet access"):
        tailscale.Client(ID, SECRET, httpx.MockTransport(down)).devices()


@pytest.mark.parametrize("scope", ["devices:core", "all", "devices:core:read auth_keys", ""])
def test_a_credential_that_can_do_more_than_read_is_refused(env, scope):
    c, _, fake, _ = env
    fake.scope = scope
    r = connect(c)
    assert r.status_code == 400 and "more than read" in r.json()["detail"]
    assert all("/devices" not in path for _, _, path in fake.calls)  # not even used once


def test_little_is_stored_and_the_secret_never_comes_back(env):
    c, sc, fake, _ = env
    r = connect(c)
    assert r.status_code == 200 and SECRET not in r.text
    with sc.engine.sessions() as s:
        row = s.get(Integration, "tailscale")
        stored = json.dumps(row.state) + row.secret
    for private in (SECRET, "someone@example.com", "203.0.113.5"):
        assert private not in stored
    assert {host for _, host, _ in fake.calls} == {"api.tailscale.com"}


def test_address_and_name_together_link_a_device_anything_less_asks(env):
    c, *_ = env
    connect(c)
    away, home = names(c)
    assert set(home) == {"router"} and set(away) == {"work-laptop", "pve1", "hotel-tablet"}
    assert [m["name"] for m in away["pve1"]["maybe"]] == ["pve1"]  # name only
    assert [m["name"] for m in away["hotel-tablet"]["maybe"]] == ["10.20.0.30"]  # address only: never assumed
    assert away["work-laptop"]["maybe"] == [] and away["work-laptop"]["online"] is False
    home_ = c.get("/api/v1/home").json()
    assert home_["summary"]["devices"] == 4  # remote devices don't inflate the inventory
    assert home_["remote"]["via"] == next(n["id"] for n in home_["graph"]["nodes"] if n["gateway"])


def test_the_users_answer_wins_and_survives_the_next_sync(env):
    c, sc, fake, vault = env
    connect(c)
    pve = next(n["id"] for n in c.get("/api/v1/graph").json()["nodes"] if n["name"] == "pve1")
    assert c.post("/api/v1/remote/n3/same", json={"entity_id": pve}).status_code == 200
    c.post("/api/v1/remote/n4/same", json={"entity_id": None})
    c.post("/api/v1/remote/n1/same", json={"entity_id": None})  # overrules the automatic link
    assert tailscale.sync(sc.engine, vault, httpx.MockTransport(fake)) == 4
    away, home = names(c)
    assert set(home) == {"pve1"} and away["hotel-tablet"]["maybe"] == [] and "router" in away
    assert c.post("/api/v1/remote/nope/same", json={}).status_code == 404
    assert c.post("/api/v1/remote/n3/same", json={"entity_id": "nope"}).status_code == 404


def test_a_phone_that_left_home_moves_to_the_remote_box(env):
    c, sc, fake, vault = env
    fake.devices[0]["clientConnectivity"]["endpoints"] = ["192.168.77.5:41641"]  # on someone else's network
    connect(c)
    router = next(n["id"] for n in c.get("/api/v1/graph").json()["nodes"] if n["gateway"])
    c.post("/api/v1/remote/n1/same", json={"entity_id": router})
    with sc.engine.sessions.begin() as s:
        g, nets = build_graph(s), network_details(s)
        assert router in remote.view(s, g, nets)["at_home"]  # seen at home minutes ago: not yet
        later = remote.view(s, g, nets, dt.datetime.now(dt.UTC) + dt.timedelta(hours=3))
    assert later["away"] == [router] and router not in later["at_home"]
    assert next(d for d in later["devices"] if d["id"] == "ts:n1")["home"]["id"] == router


def test_insights_about_remote_access(env):
    c, sc, *_ = env
    connect(c)
    from scavenger.model.insights import insights
    with sc.engine.sessions.begin() as s:
        found = {i["rule"]: i for i in insights(s, build_graph(s), limit=20)}
    assert found["tailscale-expiry"]["title"] == "router's Tailscale login runs out in 5 days"  # not the laptop's
    assert c.get("/api/v1/integrations/tailscale").json()["expiring"] == [{"name": "router", "days": 5}]
    assert "10.20.0.0/24 through router" in found["tailscale-reach-router"]["title"]


def test_a_failed_sync_keeps_the_last_list_and_says_why(env):
    c, sc, fake, vault = env
    connect(c)
    fake.scope = "all"
    assert tailscale.sync(sc.engine, vault, httpx.MockTransport(fake)) is None
    st = c.get("/api/v1/integrations/tailscale").json()
    assert "more than read" in st["error"] and st["remote"] == 3
    assert c.post("/api/v1/integrations/tailscale/check").status_code == 400


def test_hostile_answers_are_bounded(env):
    c, sc, fake, _ = env
    fake.devices = [{"nodeId": "x", "name": "<script>\x00" + "A" * 5000, "clientConnectivity": "?", "expires": 5,
                     "enabledRoutes": ["nonsense"], "addresses": "no"}, "junk", {}]
    assert connect(c).status_code == 200
    d = c.get("/api/v1/home").json()["remote"]["devices"]
    assert len(d) == 1 and len(d[0]["name"]) <= 120 and "\x00" not in d[0]["name"]


def test_disconnect_forgets_everything(env):
    c, sc, *_ = env
    connect(c)
    assert c.delete("/api/v1/integrations/tailscale").json() == {"connected": False}
    with sc.engine.sessions() as s:
        assert s.get(Integration, "tailscale") is None


def test_suggested_only_when_the_router_uses_tailscale():
    ids = lambda **kw: [x["id"] for x in next_steps({"nodes": []}, **kw)]  # noqa: E731
    assert "connect-tailscale" not in ids()
    assert "connect-tailscale" in ids(uses_tailscale=True)
    assert "connect-tailscale" not in ids(uses_tailscale=True, connected={"tailscale"})
