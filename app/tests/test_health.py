"""Network health: off by default, gentle, fair about silence, and speed tests that can't be abused."""

import asyncio
import datetime as dt

import httpx
import pytest
from fastapi.testclient import TestClient

from scavenger import monitor as mon
from scavenger.api import create_app
from scavenger.auth import SetupCode
from scavenger.model import health
from scavenger.model.store import PingBucket, SpeedTest, now
from tests.test_api import PASSWORD
from tests.test_discovery import FakeNet, make_scanner


@pytest.fixture
def env(tmp_path):
    sc = make_scanner(FakeNet())
    asyncio.run(sc.run_once())
    pinged = []

    async def pinger(ip):
        pinged.append(ip)
        return c.answers.get(ip, [1.0, 2.0, 3.0])
    m = mon.Monitor(sc.engine, pinger)
    setup = SetupCode(tmp_path)
    c = TestClient(create_app(sc, setup, web_dir=tmp_path / "noweb", monitor=m), base_url="http://scavenger.test")
    c.post("/api/v1/setup", json={"code": setup.get_or_create(), "name": "A", "username": "a", "password": PASSWORD})
    c.m, c.sc, c.pinged, c.answers = m, sc, pinged, {}
    c.pve = next(n["id"] for n in c.get("/api/v1/graph").json()["nodes"] if n["name"] == "pve1")
    return c


def put(c, eid, *rows):
    """rows: (hours ago, sent, got, average ms)"""
    with c.sc.engine.sessions.begin() as s:
        for ago, sent, got, ms in rows:
            s.merge(PingBucket(entity_id=eid, at=mon.bucket(now() - dt.timedelta(hours=ago)), sent=sent, got=got,
                               total_ms=got * ms, worst_ms=ms))


def look(c, eid):
    with c.sc.engine.sessions() as s:
        return health.view(s, {"nodes": [{"id": eid, "name": "x", "category": "server"}]}).get(eid)


def test_nothing_is_pinged_until_switched_on(env):
    asyncio.run(env.m.one_round(0))
    assert env.pinged == [] and env.get("/api/v1/health").json()["ping"] is False
    env.patch("/api/v1/health", json={"ping": True})
    asyncio.run(env.m.one_round(0))
    assert "10.20.0.10" in env.pinged and len(set(env.pinged)) == len(env.pinged)
    h = env.get("/api/v1/health").json()
    got = h["devices"][env.pve]
    assert (got["state"], got["ms"], got["loss"], got["usual"]) == ("good", 2.0, 0.0, 2.0)
    assert env.get("/api/v1/home").json()["health"][env.pve]["ms"] == 2.0
    env.patch("/api/v1/health", json={"ping": False})
    assert env.get("/api/v1/home").json()["health"] == {}


def test_a_device_that_never_answers_is_left_alone_and_not_judged(env):
    env.patch("/api/v1/health", json={"ping": True})
    env.answers["10.20.0.10"] = [None, None, None]
    for _ in range(6):
        asyncio.run(env.m.one_round(0))
    assert env.pinged.count("10.20.0.10") == 3  # then hours of peace
    assert env.pve not in env.get("/api/v1/health").json()["devices"]


def test_dropping_slow_and_off_are_told_apart(env):
    put(env, env.pve, *[(i / 4, 9, 9, 2.0) for i in range(1, 20)])
    assert look(env, env.pve)["state"] == "good"
    put(env, env.pve, *[(i / 4, 9, 8, 2.0) for i in range(1, 20)])
    assert (look(env, env.pve)["state"], look(env, env.pve)["why"]) == ("fair", "dropping")
    put(env, env.pve, *[(i / 4, 9, 6, 2.0) for i in range(1, 20)])
    assert look(env, env.pve)["state"] == "poor"
    put(env, env.pve, *[(i / 4, 9, 9, 2.0) for i in range(1, 20)], *[(i / 4, 9, 0, 0) for i in range(1, 5)])
    assert (look(env, env.pve)["state"], look(env, env.pve)["loss"]) == ("off", 0.0)  # off isn't a bad connection
    put(env, env.pve, *[(i / 4, 9, 9, 90.0) for i in range(1, 20)], *[(i, 9, 9, 2.0) for i in range(8, 160)])
    assert look(env, env.pve)["why"] == "slower than usual"


def test_insights_only_while_tracking(env):
    put(env, env.pve, *[(i / 4, 9, 6, 2.0) for i in range(1, 20)])

    def rules():
        return [i["rule"] for i in env.get("/api/v1/home").json()["insights"]]
    assert "health-loss" not in rules()
    env.patch("/api/v1/health", json={"ping": True})
    assert "health-loss" in rules()
    put(env, env.pve, *[(i / 4, 9, 9, 2.0) for i in range(5, 20)], *[(i / 4, 9, 0, 0) for i in range(1, 5)])
    assert "health-off" in rules()


def test_history(env):
    put(env, env.pve, (1, 9, 9, 4.0), (2, 9, 0, 0), (50, 9, 8, 8.0))
    day = env.get(f"/api/v1/health/{env.pve}").json()["points"]
    assert [(p["ms"], p["lost"]) for p in day] == [(None, 100.0), (4.0, 0.0)]
    assert len(env.get(f"/api/v1/health/{env.pve}?hours=168").json()["points"]) == 3
    assert env.get(f"/api/v1/health/{env.pve}?hours=5").status_code == 422
    assert env.get("/api/v1/health/nobody").status_code == 404
    put(env, env.pve, (24 * 40, 9, 9, 1.0))
    env.m.prune()
    with env.sc.engine.sessions() as s:
        assert s.query(PingBucket).count() == 3


def test_helper_output_and_failure():
    assert mon.parse("1.25\nlost\n99999\nnan") == [1.25, None, None, None]
    with pytest.raises(mon.MonitorError):
        asyncio.run(mon.ping("10.0.0.1"))  # no helper in the test image


def test_speed_of_a_device(env):
    done = {"down": 480.5, "up": 200, "ping": 3}
    assert env.get("/api/v1/speed/down").status_code == 409  # only during a test
    assert env.post("/api/v1/speed/done", json=done).status_code == 409
    assert env.post("/api/v1/speed/start").status_code == 200
    assert env.post("/api/v1/speed/start").status_code == 409
    assert env.get("/api/v1/speed/ping").status_code == 200
    assert len(env.get("/api/v1/speed/down").content) == 100 * 1024 * 1024
    assert env.post("/api/v1/speed/up", content=b"x" * 1000).json() == {"bytes": 1000}
    assert env.post("/api/v1/speed/up", content=b"x" * (33 * 1024 * 1024)).status_code == 413
    assert env.post("/api/v1/speed/done", json={**done, "down": -1}).status_code == 422
    t = env.post("/api/v1/speed/done", json=done).json()["tests"]
    assert t[0]["down"] == 480.5 and t[0]["device"] is None  # the test client has no address on this network


def test_internet_speed(env, monkeypatch):
    monkeypatch.setattr(mon, "DOWN_SECONDS", 0.2)
    monkeypatch.setattr(mon, "UP_SECONDS", 0.2)
    hosts = set()

    def web(r):
        hosts.add(r.url.host)
        size = 100000 if r.url.params.get("bytes", "0") != "0" else 0
        return httpx.Response(200, stream=httpx.ByteStream(b"x" * size))
    env.m.transport = httpx.MockTransport(web)
    r = env.post("/api/v1/speed/internet")
    assert r.status_code == 200, r.text
    assert r.json()["internet"][0]["down"] > 0 and hosts == {"speed.cloudflare.com"}
    env.m.transport = httpx.MockTransport(lambda r: httpx.Response(503))
    assert env.post("/api/v1/speed/internet").status_code == 400 and env.m.testing is False


def test_nightly_only_if_asked_at_night_and_once(env):
    night, day = dt.datetime(2030, 1, 1, 3, 30), dt.datetime(2030, 1, 1, 14)
    assert not env.m.due(night)
    env.patch("/api/v1/health", json={"daily": True})
    assert env.m.due(night) and not env.m.due(day)
    with env.sc.engine.sessions.begin() as s:
        s.add(SpeedTest(kind="internet", at=now(), down=1, up=1, ping=1))
    assert not env.m.due(night)


def test_everything_needs_a_login(env):
    env.cookies.clear()
    for m, p in (("GET", "health"), ("PATCH", "health"), ("GET", "health/x"), ("POST", "speed/start"),
                 ("GET", "speed/down"), ("POST", "speed/up"), ("POST", "speed/done"), ("POST", "speed/internet"),
                 ("GET", "speed/ping")):
        assert env.request(m, "/api/v1/" + p, json={} if m != "GET" else None).status_code == 401, p


def test_a_test_through_the_router_is_never_put_down_to_the_router(env, monkeypatch):
    from scavenger import api_health
    nodes = env.get("/api/v1/graph").json()["nodes"]
    router = next(n["id"] for n in nodes if n["gateway"])
    where = {router: "testclient", env.pve: "10.20.0.10"}
    monkeypatch.setattr(api_health, "address", lambda s, e: where.get(e))

    def test(**kw):
        env.post("/api/v1/speed/start")
        return env.post("/api/v1/speed/done", json={"down": 1, "up": 1, "ping": 1, **kw}).json()["tests"][0]
    t = test()
    assert t["device"] is None and t["via_router"]
    assert test(entity_id="nobody")["device"] is None
    r = env.patch(f"/api/v1/speed/{t['id']}", json={"entity_id": env.pve}).json()["tests"]
    assert next(x for x in r if x["id"] == t["id"])["device"]["name"] == "pve1"
    assert test(entity_id=env.pve)["device"]["name"] == "pve1"  # remembered by that browser
    where.clear()
    where[env.pve] = "testclient"
    other = next(n["id"] for n in nodes if n["id"] not in (router, env.pve))
    assert test(entity_id=other)["device"]["name"] == "pve1"  # the network knows better
    assert env.patch("/api/v1/speed/9999", json={"entity_id": env.pve}).status_code == 404


def test_phones_nap(env):
    put(env, env.pve, *[(i / 4, 9, 5, 200.0) for i in range(1, 20)])
    with env.sc.engine.sessions() as s:
        got = health.view(s, {"nodes": [{"id": env.pve, "name": "x", "category": "phone"}]})[env.pve]
    assert got["state"] == "good" and look(env, env.pve)["state"] == "poor"


def test_night_is_yours_not_the_servers(env):
    env.patch("/api/v1/health", json={"daily": True, "offset": 480})
    assert abs((env.m.local() - now()) - dt.timedelta(hours=8)) < dt.timedelta(seconds=5)
    assert env.patch("/api/v1/health", json={"offset": 5000}).status_code == 422
