"""Cloudflare Tunnels: what is public, where it leads, and never claiming more protection than is certain."""

import asyncio
import json

import httpx
import pytest
from fastapi.testclient import TestClient

from scavenger.api import create_app
from scavenger.auth import SetupCode
from scavenger.integrations import cloudflare
from scavenger.model.graph import build_graph
from scavenger.model.insights import insights
from scavenger.model.store import Integration
from scavenger.vault import Vault
from tests.test_api import PASSWORD
from tests.test_discovery import FakeNet, make_scanner

TOKEN = "example-token"
ACC, T1, T2, Z = "a" * 32, "11111111-1111-1111-1111-111111111111", "22222222-2222-2222-2222-222222222222", "f" * 32


class FakeCloudflare:
    def __init__(self):
        b = f"/accounts/{ACC}"
        self.calls = []
        self.data = {
            "/accounts": [{"id": ACC, "name": "someone@example.com's Account"}],
            f"{b}/cfd_tunnel": [{"id": T1, "name": "home", "status": "healthy", "config_src": "cloudflare",
                                 "connections": [{"origin_ip": "203.0.113.9"}]}],
            f"{b}/cfd_tunnel/{T1}/configurations": {"config": {"ingress": [
                {"hostname": "www.example.com", "service": "http://localhost:8080"},
                {"hostname": "pve.example.com", "service": "https://10.20.0.10:8006"},
                {"hostname": "private.example.com", "service": "http://user:hunter2@router.lan:80"},
                {"hostname": "app.example.com", "path": "/api", "service": "http://web:3000"},
                {"service": "http_status:404"}]}},
            f"{b}/access/apps": [{"type": "self_hosted", "domain": "private.example.com"},
                                 {"type": "app_launcher", "domain": "www.example.com"}],
            f"{b}/teamnet/routes": [{"tunnel_id": T1, "network": "10.20.0.0/24"}],
            "/zones": [{"id": Z}], f"/zones/{Z}/dns_records": [],
        }

    def __call__(self, r: httpx.Request) -> httpx.Response:
        self.calls.append((r.method, r.url.host))
        if r.headers.get("authorization") != f"Bearer {TOKEN}":
            return httpx.Response(400, json={"success": False})
        result = self.data.get(r.url.path.removeprefix("/client/v4"))
        if isinstance(result, httpx.Response):
            return result
        if result is None:
            return httpx.Response(403, json={"success": False, "errors": [{"message": "Authentication error"}]})
        return httpx.Response(200, json={"success": True, "result": result})


@pytest.fixture
def env(tmp_path):
    net = FakeNet()
    sc = make_scanner(net)
    asyncio.run(sc.run_once())
    setup, fake, vault = SetupCode(tmp_path), FakeCloudflare(), Vault(tmp_path / "k")
    c = TestClient(create_app(sc, setup, web_dir=tmp_path / "noweb", vault=vault,
                              cloudflare_transport=httpx.MockTransport(fake)), base_url="http://scavenger.test")
    c.post("/api/v1/setup", json={"code": setup.get_or_create(), "name": "A", "username": "a", "password": PASSWORD})
    c.sc, c.fake, c.vault, c.net = sc, fake, vault, net
    return c


def connect(c, token=TOKEN):
    return c.post("/api/v1/integrations/cloudflare", json={"token": token})


def doors(c):
    return {d["hostname"]: d for d in c.get("/api/v1/home").json()["public"]["doors"]}


def sync(c):
    return cloudflare.sync(c.sc.engine, c.vault, httpx.MockTransport(c.fake))


def node(c, name):
    return next(n["id"] for n in c.get("/api/v1/graph").json()["nodes"] if n["name"] == name)


def rules(c):
    with c.sc.engine.sessions.begin() as s:
        return {i["rule"]: i for i in insights(s, build_graph(s), limit=30)}


def test_needs_signing_in(env):
    env.post("/api/v1/logout")
    assert connect(env).status_code == 401
    assert env.post(f"/api/v1/tunnels/{T1}/machine", json={}).status_code == 401
    assert env.post("/api/v1/doors/x/target", json={}).status_code == 401


def test_bad_tokens_are_explained(env):
    assert "didn't accept" in connect(env, "nope").json()["detail"]
    assert "doesn't look like" in connect(env, "two words").json()["detail"]
    assert connect(env, "café").status_code == 400
    del env.fake.data[f"/accounts/{ACC}/cfd_tunnel"]
    assert "Cloudflare Tunnel: Read" in connect(env).json()["detail"]
    assert env.get("/api/v1/home").json()["public"] is None


@pytest.mark.parametrize("answer", [[], None])
def test_a_narrow_token_that_cant_list_accounts_asks_for_the_account(env, answer):
    env.fake.data["/accounts"] = answer  # an empty list, or refused
    env.fake.data["/user/tokens/verify"] = {"status": "active"}
    r = connect(env)
    assert r.status_code == 409 and "Account ID" in r.json()["detail"]

    def with_account(a):
        return env.post("/api/v1/integrations/cloudflare", json={"token": TOKEN, "account": a})
    assert with_account("my account").status_code == 409
    assert "Check the Account ID" in with_account("b" * 32).json()["detail"]
    r = with_account(f"https://dash.cloudflare.com/{ACC}/home")
    assert r.status_code == 200 and len(r.json()["doors"]) == 4 and ACC not in r.text
    assert sync(env) == 4  # remembered for later


def test_reads_only_and_stores_little(env):
    r = connect(env)
    assert r.status_code == 200, r.text
    assert set(env.fake.calls) == {("GET", "api.cloudflare.com")}
    with env.sc.engine.sessions() as s:
        row = s.get(Integration, "cloudflare")
        stored = json.dumps(row.state) + row.secret + r.text
    for private in (TOKEN, "someone@example.com", "203.0.113.9", "hunter2"):
        assert private not in stored


def test_where_each_address_leads(env):
    connect(env)
    d = doors(env)
    assert set(d) == {"www.example.com", "pve.example.com", "private.example.com", "app.example.com"}
    assert d["pve.example.com"]["target"]["name"] == "pve1"  # by address
    assert d["private.example.com"]["target"]["name"] == "router"  # by name
    assert d["www.example.com"]["target"] is None  # localhost: on the tunnel's machine, not known yet
    assert d["app.example.com"]["label"] == "app.example.com (/api)"
    pve = node(env, "pve1")
    env.post(f"/api/v1/tunnels/{T1}/machine", json={"entity_id": pve})
    d = doors(env)
    assert d["www.example.com"]["target"]["id"] == pve and d["app.example.com"]["target"]["id"] == pve
    cam = node(env, "10.20.0.30")
    env.post(f"/api/v1/doors/{d['app.example.com']['id']}/target", json={"entity_id": cam})
    assert sync(env) == 4  # the answers survive a sync
    assert doors(env)["app.example.com"]["target"]["id"] == cam
    assert set(env.get("/api/v1/home").json()["public"]["public"]) == {pve, cam, node(env, "router")}


def test_a_tunnel_that_runs_elsewhere_isnt_pinned_on_a_home_device(env):
    connect(env)
    env.post(f"/api/v1/tunnels/{T1}/machine", json={"entity_id": None})
    d = doors(env)["www.example.com"]
    assert d["target"] is None and d["elsewhere"] is True
    assert env.post("/api/v1/tunnels/nope/machine", json={}).status_code == 404
    assert env.post(f"/api/v1/tunnels/{T1}/machine", json={"entity_id": "nope"}).status_code == 404


def test_a_tunnel_running_on_two_machines(env):
    tunnel = env.fake.data[f"/accounts/{ACC}/cfd_tunnel"][0]
    tunnel["connections"] = [{"client_id": x} for x in ("a", "a", "b", "b")]
    connect(env)
    pve, router = node(env, "pve1"), node(env, "router")

    def say(slot, e):
        return env.post(f"/api/v1/tunnels/{T1}/machine", json={"entity_id": e, "slot": slot})

    def seen():
        t = env.get("/api/v1/home").json()["public"]["tunnels"][0]
        return [m["name"] for m in t["machines"]], t["answered"], len(t["slots"])
    assert seen() == ([], False, 2)
    say(0, pve)
    assert seen() == (["pve1"], False, 2)
    say(1, router)
    assert seen() == (["pve1", "router"], True, 2)
    assert doors(env)["www.example.com"]["target"] is None  # localhost: could be either, so never guessed
    assert say(2, pve).status_code == 404
    tunnel["connections"] = []  # both stopped for a moment: the answers are kept
    sync(env)
    assert seen() == (["pve1", "router"], True, 2)


def test_an_answer_saved_by_version_0_5_0_still_counts(env):
    connect(env)
    with env.sc.engine.sessions.begin() as s:
        row = s.get(Integration, "cloudflare")
        row.state = {**row.state, "machines": {T1: node(env, "pve1")}}
    assert doors(env)["www.example.com"]["target"]["name"] == "pve1"


def test_two_devices_with_one_name_are_never_guessed(env):
    env.net.hosts["10.20.0.44"] = "0C:11:22:00:00:44"
    asyncio.run(env.sc.run_once())
    other = node(env, "10.20.0.44")
    env.patch(f"/api/v1/devices/{other}", json={"name": "router"})
    connect(env)
    assert doors(env)["private.example.com"]["target"] is None


@pytest.mark.parametrize(("apps", "expected"), [
    ([], "open"),
    (None, "unknown"),
    ([{"domain": "app.example.com"}], "login"),
    ([{"self_hosted_domains": ["app.example.com/*"]}], "login"),
    ([{"destinations": [{"type": "public", "uri": "app.example.com"}]}], "login"),
    ([{"domain": "*.example.com"}], "login"),
    ([{"domain": "app.example.com/admin"}], "partly"),
    ([{"domain": "app.example.com"}, {"domain": "app.example.com/hook", "policies": [{"decision": "bypass"}]}],
     "partly"),
    ([{"domain": "app.example.com", "policies": [{"decision": "bypass"}]}], "open"),
    ([{"domain": "app.example.com", "type": "app_launcher"}], "open"),
    ([{"domain": "example.com"}], "open"),
    ([{"domain": "*.other.com"}, {"domain": "*pp.example.org"}], "open"),
])
def test_protection_is_never_overstated(apps, expected):
    assert cloudflare.protection("app.example.com", apps) == expected


def test_wildcards_dont_reach_further_than_certain():
    assert cloudflare.protection("a.b.example.com", [{"domain": "*.example.com"}]) == "open"
    assert cloudflare.protection("*.example.com", [{"domain": "app.example.com"}]) == "open"


def test_without_access_permission_logins_are_unknown(env):
    del env.fake.data[f"/accounts/{ACC}/access/apps"]
    connect(env)
    assert {d["protection"] for d in doors(env).values()} == {"unknown"}
    assert "public-open" not in rules(env) and "public-sensitive" not in rules(env)  # no false alarm either
    env.fake.data[f"/accounts/{ACC}/access/apps"] = httpx.Response(
        403, json={"success": False, "errors": [{"message": "access.api.error.not_enabled"}]})
    sync(env)
    assert {d["protection"] for d in doors(env).values()} == {"open"}  # Access was never switched on


def test_tunnels_set_up_in_a_file_use_dns(env):
    env.fake.data[f"/accounts/{ACC}/cfd_tunnel"].append(
        {"id": T2, "name": "file", "status": "healthy", "config_src": "local"})
    env.fake.data[f"/zones/{Z}/dns_records"] = [{"name": "blog.example.com", "content": f"{T2}.cfargotunnel.com"},
                                              {"name": "x.example.com", "content": "elsewhere.example.net"}]
    connect(env)
    d = doors(env)["blog.example.com"]
    assert d["host"] is None and d["target"] is None
    assert env.get("/api/v1/home").json()["public"]["needs_dns"] is False
    del env.fake.data[f"/zones/{Z}/dns_records"]
    sync(env)
    assert env.get("/api/v1/home").json()["public"]["needs_dns"] is True


def test_insights_put_what_the_internet_can_see_first(env):
    connect(env)
    with env.sc.engine.sessions.begin() as s:
        first = insights(s, build_graph(s))[0]
    assert first["rule"] == "public-sensitive" and "pve1" in first["title"] and first["level"] == "action"
    assert "www.example.com" in rules(env)["public-open"]["explanation"]
    assert "private.example.com" not in rules(env)["public-open"]["explanation"]
    env.fake.data[f"/accounts/{ACC}/cfd_tunnel"][0]["status"] = "down"
    sync(env)
    found = rules(env)
    assert "tunnel-down" in found and "public-open" not in found and "public-sensitive" not in found


def test_an_address_leading_to_a_device_thats_gone(env):
    connect(env)
    cam = node(env, "10.20.0.30")
    env.post(f"/api/v1/doors/{doors(env)['www.example.com']['id']}/target", json={"entity_id": cam})
    assert "public-broken" not in rules(env)
    del env.net.hosts["10.20.0.30"]
    for _ in range(4):
        asyncio.run(env.sc.run_once())
    assert "10.20.0.30" in rules(env)["public-broken"]["explanation"]


def test_the_design_flags_new_lost_and_unprotected_addresses(env):
    connect(env)
    env.post("/api/v1/design/adopt")

    def found():
        return {f["key"].split(":")[0]: f for f in env.get("/api/v1/home").json()["design"]["findings"]
                if "public" in f["key"] or "unprotected" in f["key"]}
    assert found() == {}
    ingress = env.fake.data[f"/accounts/{ACC}/cfd_tunnel/{T1}/configurations"]["config"]["ingress"]
    ingress.insert(0, {"hostname": "new.example.com", "service": "http://localhost:1"})
    gone = ingress.pop(1)
    env.fake.data[f"/accounts/{ACC}/access/apps"] = []
    sync(env)
    f = found()
    assert f["public"]["title"] == "new.example.com is now public"
    assert gone["hostname"] in f["nopublic"]["title"]
    assert "private.example.com" in f["unprotected"]["title"]
    for kind, action in (("public", "add"), ("nopublic", "remove"), ("unprotected", "update")):
        assert env.post("/api/v1/design/act", json={"key": f[kind]["key"], "action": "ignore" if action == "x"
                                                    else action}).status_code == 200
    assert found() == {}
    assert env.post("/api/v1/design/act", json={"key": "public:nope", "action": "add"}).status_code == 422


def test_a_design_made_before_cloudflare_asks_once(env):
    env.post("/api/v1/design/adopt")
    connect(env)
    f = [x for x in env.get("/api/v1/home").json()["design"]["findings"] if x["key"].startswith("public")]
    assert [x["key"] for x in f] == ["public-all:"]
    env.post("/api/v1/design/act", json={"key": "public-all:", "action": "add"})
    assert not [x for x in env.get("/api/v1/home").json()["design"]["findings"] if x["key"].startswith("public")]


def test_a_failed_sync_keeps_the_last_list(env):
    connect(env)
    env.post("/api/v1/design/adopt")
    env.fake.data["/accounts"] = httpx.Response(500)
    assert sync(env) is None
    home = env.get("/api/v1/home").json()
    assert home["public"]["error"] and len(home["public"]["doors"]) == 4
    assert not [f for f in home["design"]["findings"] if f["key"].startswith("nopublic")]
    assert env.post("/api/v1/integrations/cloudflare/check").status_code == 400


def test_hostile_answers_are_bounded(env):
    env.fake.data["/accounts"].append({"id": "../../evil"})
    env.fake.data[f"/accounts/{ACC}/cfd_tunnel"] += [{"id": "../x"}, "junk"]
    env.fake.data[f"/accounts/{ACC}/cfd_tunnel/{T1}/configurations"] = {"config": {"ingress": [
        "junk", {"hostname": "<b>\x00" + "a" * 999, "service": "http://[bad", "originRequest": 5},
        {"hostname": "p.example.com", "service": "http://x:99999"}]}}
    env.fake.data[f"/accounts/{ACC}/access/apps"] = [{"domain": 5, "destinations": ["x"], "policies": "no"}]
    assert connect(env).status_code == 200
    assert all(len(d["hostname"]) <= 253 and "\x00" not in d["hostname"]
               for d in env.get("/api/v1/home").json()["public"]["doors"])


def test_disconnect_forgets_everything(env):
    connect(env)
    env.delete("/api/v1/integrations/cloudflare")
    with env.sc.engine.sessions() as s:
        assert s.get(Integration, "cloudflare") is None
    assert env.get("/api/v1/home").json()["public"] is None


def test_a_shared_address_is_never_called_a_shield():
    import inspect

    from scavenger.model import insights as module
    assert "exposed by accident" not in inspect.getsource(module)
