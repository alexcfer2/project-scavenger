"""What Home Assistant gets: differences and alerts, with a key that opens nothing else."""

import asyncio
import base64
import datetime as dt
import json

import pytest

from scavenger import monitor as mon
from scavenger.model import health
from scavenger.model.store import ApiKey, PingBucket, SpeedTest, now
from tests.test_design import env  # noqa: F401


@pytest.fixture
def c(env):  # noqa: F811
    env[0].post("/api/v1/design/adopt")
    env[0].net, env[0].sc = env[2], env[1]
    return env[0]


def unpack(code):
    body = code.removeprefix("scavenger-")
    return json.loads(base64.urlsafe_b64decode(body + "=" * (-len(body) % 4)))


def key(c):
    return unpack(c.post("/api/v1/keys", json={}).json()["code"])["key"]


def read(c, k):
    return c.get("/api/v1/alerts", headers={"Authorization": f"Bearer {k}"})


def test_a_key_reads_alerts_and_nothing_else(c):
    k = key(c)
    cookies = dict(c.cookies)
    c.cookies.clear()
    r = read(c, k)
    assert r.status_code == 200
    assert set(r.json()) == {"version", "devices", "checked_at", "design", "differences", "alerts", "internet"}
    for path in ("home", "graph", "keys", "design", "security"):
        assert c.get(f"/api/v1/{path}", headers={"Authorization": f"Bearer {k}"}).status_code == 401
    assert read(c, "wrong").status_code == 401 and c.get("/api/v1/alerts").status_code == 401
    c.cookies.update(cookies)
    assert c.get("/api/v1/keys").json()["keys"][0]["last_used"]
    assert c.get("/api/v1/home").json()["connections"]["homeassistant"]["count"] == 1
    with c.sc.engine.sessions() as s:
        assert k not in str([(x.id, x.name, x.key_hash) for x in s.query(ApiKey)])
    c.delete(f"/api/v1/keys/{c.get('/api/v1/keys').json()['keys'][0]['id']}")
    assert read(c, k).status_code == 401


def test_being_signed_in_is_not_a_key_and_guessing_is_limited(c):
    assert c.get("/api/v1/alerts").status_code == 401
    codes = [read(c, f"guess-{i}").status_code for i in range(30)]
    assert codes.count(401) <= 20 and codes[-1] == 429


def test_the_code_says_where_and_which_certificate(c):
    assert unpack(c.post("/api/v1/keys", json={}).json()["code"])["url"] == "http://scavenger.test"
    c.app.state.secure |= {"port": 8089, "fingerprint": "ab" * 32}
    got = unpack(c.post("/api/v1/keys", json={"name": "x"}).json()["code"])
    assert got["url"] == "https://scavenger.test:8089" and got["cert"] == "ab" * 32
    for _ in range(8):
        c.post("/api/v1/keys", json={})
    assert c.post("/api/v1/keys", json={}).status_code == 400


def test_news_is_what_changed_not_plans_or_doubts(c):
    k = key(c)
    kinds = {d["kind"] for d in read(c, k).json()["differences"]}
    assert "unknown" not in kinds and "plan" not in kinds and "missing" not in kinds
    c.net.hosts["10.20.0.77"] = "0C:99:88:00:00:77"
    asyncio.run(c.sc.run_once())
    got = read(c, k).json()
    assert [d["title"] for d in got["differences"] if d["kind"] == "unexpected"] == ["10.20.0.77 isn't in your design"]
    assert "new-devices" not in [a["key"] for a in got["alerts"]]  # said once


def pings(c, eid, answering):
    with c.sc.engine.sessions.begin() as s:
        for i in range(1, 12):
            s.merge(PingBucket(entity_id=eid, at=mon.bucket(now() - dt.timedelta(minutes=15 * i)), sent=9,
                               got=9 if answering or i > 4 else 0, total_ms=9.0, worst_ms=1.0))


def test_pings_notice_a_missing_device_long_before_scans_do(c):
    k = key(c)
    pve = next(n["id"] for n in c.get("/api/v1/graph").json()["nodes"] if n["name"] == "pve1")
    pings(c, pve, False)
    assert not [d for d in read(c, k).json()["differences"] if d["kind"] == "missing"]  # not tracking
    c.patch("/api/v1/health", json={"ping": True})
    assert [d["title"] for d in read(c, k).json()["differences"] if d["kind"] == "missing"] == ["pve1 is missing"]
    c.post(f"/api/v1/design/devices/{pve}", json={"expect": "offline_ok"})
    assert not [d for d in read(c, k).json()["differences"] if d["kind"] == "missing"]


def test_everything_going_quiet_at_once_is_not_everything_missing(c):
    c.patch("/api/v1/health", json={"ping": True})
    nodes = [{"id": f"d{i}", "name": f"d{i}", "category": "server"} for i in range(6)]
    for n in nodes[:3]:
        pings(c, n["id"], False)
    for n in nodes[3:]:
        pings(c, n["id"], True)
    with c.sc.engine.sessions() as s:
        assert health.quiet(s, {"nodes": nodes}) == {"d0", "d1", "d2"}
    pings(c, "d3", False)
    with c.sc.engine.sessions() as s:
        assert health.quiet(s, {"nodes": nodes}) == set()


def test_the_latest_internet_speed(c):
    k = key(c)
    assert read(c, k).json()["internet"] is None
    with c.sc.engine.sessions.begin() as s:
        for hours, down in ((30, 10.0), (2, 90.5), (50, 20.0)):
            s.add(SpeedTest(kind="internet", at=now() - dt.timedelta(hours=hours), down=down, up=5.0, ping=1.0))
        s.add(SpeedTest(kind="device", at=now(), down=999.0, up=1.0, ping=1.0))
    assert read(c, k).json()["internet"]["down"] == 90.5
