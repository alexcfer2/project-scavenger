"""First run, accounts and the API (THREAT-MODEL.md §4.2), against fake collectors."""

import asyncio

import pytest
from fastapi.testclient import TestClient

from scavenger.api import create_app
from scavenger.auth import SetupCode
from tests.test_discovery import FakeNet, make_scanner

PASSWORD = "correct horse battery"


@pytest.fixture
def env(tmp_path):
    sc = make_scanner(FakeNet())
    asyncio.run(sc.run_once())
    setup = SetupCode(tmp_path)
    code = setup.get_or_create()
    client = TestClient(create_app(sc, setup, web_dir=tmp_path / "noweb"), base_url="http://scavenger.test")
    return client, code, setup


def claim(client, code):
    return client.post("/api/v1/setup", json={"code": code, "name": "Alex", "username": "alex", "password": PASSWORD})


def test_nothing_is_readable_before_signing_in(env):
    client, code, _ = env
    assert client.get("/healthz").json() == {"status": "ok"}
    assert client.get("/api/v1/session").json() == {"claimed": False, "user": None, "https_port": None}
    for path in ("/api/v1/home", "/api/v1/graph", "/api/v1/status", "/api/v1/runs"):
        assert client.get(path).status_code == 401


def test_first_run_claim_needs_the_setup_code(env):
    client, code, setup = env
    assert claim(client, "wrong-code").status_code == 403
    r = claim(client, code)
    assert r.status_code == 201
    assert "httponly" in r.headers["set-cookie"].lower() and "samesite=strict" in r.headers["set-cookie"].lower()
    assert not setup.path.exists()  # the code is single-use
    assert client.get("/api/v1/session").json() == {"claimed": True, "user": {"name": "Alex"}, "https_port": None}
    assert claim(client, code).status_code == 409  # can't claim twice


def test_weak_passwords_are_refused(env):
    client, code, _ = env
    r = client.post("/api/v1/setup", json={"code": code, "name": "A", "username": "a", "password": "short"})
    assert r.status_code == 422 and "10 characters" in r.json()["detail"]


def test_login_logout_and_rate_limit(env):
    client, code, _ = env
    claim(client, code)
    client.post("/api/v1/logout")
    assert client.get("/api/v1/home").status_code == 401
    for _ in range(5):
        assert client.post("/api/v1/login", json={"username": "alex", "password": "nope"}).status_code == 401
    assert client.post("/api/v1/login", json={"username": "alex", "password": PASSWORD}).status_code == 429


def test_login_works_and_username_is_case_insensitive(env):
    client, code, _ = env
    claim(client, code)
    client.post("/api/v1/logout")
    assert client.post("/api/v1/login", json={"username": "ALEX", "password": PASSWORD}).status_code == 200
    assert client.get("/api/v1/home").status_code == 200


def test_cross_site_posts_are_refused(env):
    client, code, _ = env
    r = client.post("/api/v1/setup", headers={"Origin": "http://evil.example"},
                    json={"code": code, "name": "A", "username": "a", "password": PASSWORD})
    assert r.status_code == 403


def test_home_has_summary_insights_next_steps_and_map(env):
    client, code, _ = env
    claim(client, code)
    home = client.get("/api/v1/home").json()
    assert {k: home["summary"][k] for k in ("devices", "identified", "unknown", "networks", "wan")} == {
        "devices": 4, "identified": 4, "unknown": 0, "networks": ["10.20.0.0/24"], "wan": None}  # incl. Scavenger
    rules = [i["rule"] for i in home["insights"]]
    assert "smart-devices-with-servers" in rules  # the camera shares the network with pve1
    assert "one-network" in rules
    assert [s["id"] for s in home["next_steps"]][:2] == ["connect-router", "connect-proxmox"]
    assert len(home["graph"]["nodes"]) == 4
    assert "default-src 'self'" in client.get("/api/v1/home").headers["Content-Security-Policy"]


def test_device_details(env):
    client, code, _ = env
    claim(client, code)
    nodes = client.get("/api/v1/graph").json()["nodes"]
    pve = next(n for n in nodes if n["name"] == "pve1")
    d = client.get(f"/api/v1/devices/{pve['id']}").json()
    assert d["ports"] == [22, 8006] and d["category"] == "hypervisor" and d["addresses"] == ["10.20.0.10"]
    assert client.get("/api/v1/devices/nope").status_code == 404


def test_naming_a_device_teaches_scavenger_similar_ones(env):
    client, code, _ = env
    claim(client, code)
    nodes = client.get("/api/v1/graph").json()["nodes"]
    cam = next(n for n in nodes if n["name"] == "10.20.0.30")
    r = client.patch(f"/api/v1/devices/{cam['id']}", json={"name": "Front door", "category": "camera"})
    assert r.status_code == 200 and r.json()["name"] == "Front door" and r.json()["category"] == "camera"
    assert r.json()["category_reason"] == "you said so"
    assert client.patch(f"/api/v1/devices/{cam['id']}", json={"category": "spaceship"}).status_code == 422


def test_learned_signature_recognises_a_lookalike(tmp_path):
    from scavenger.model.classify import classify, learn_key
    from scavenger.model.engine import Engine
    from scavenger.model.identity import _lookup
    from scavenger.model.observations import Identifier, IdType, Kind, Observation, Scope
    from scavenger.model.store import Entity, LearnedSignature, open_store
    engine = Engine(open_store())
    seg = Scope(kind="segment", id="eth0:10.20.0.0/24")

    def device(mac, ip):
        ident = [Identifier(type=IdType.MAC, value=mac), Identifier(type=IdType.IPV4, value=ip, scope=seg.id)]
        engine.ingest([Observation(collector="arp-sweep", run="r", scope=seg, subject=ident, kind=Kind.HOST_SEEN),
                       Observation(collector="tcp-connect", run="r", scope=seg, subject=ident[1:],
                                   kind=Kind.PORT_OPEN, data={"proto": "tcp", "port": 7000})])
        with engine.sessions() as s:
            return next(iter(_lookup(s, ident[0])))

    a, b, other = device("0C:AA:BB:00:00:01", "10.20.0.41"), device("0C:AA:BB:00:00:02", "10.20.0.42"), \
        device("0C:CC:DD:00:00:03", "10.20.0.43")
    with engine.sessions.begin() as s:
        assert classify(s, b)[0] == "unknown"
        s.get(Entity, a).user_category = "speaker_assistant"
        s.add(LearnedSignature(key=learn_key(s, a), category="speaker_assistant", example="Kitchen speaker"))
    with engine.sessions.begin() as s:
        assert classify(s, b) == ("speaker_assistant", 0.8, "it looks like Kitchen speaker, which you identified")
        assert classify(s, other)[0] == "unknown"  # another maker: not assumed to be the same
