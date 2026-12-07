"""Docker: only through a locked-down helper, little kept, and apps matched to machines and public addresses."""

import asyncio
import json

import httpx
import pytest
from fastapi.testclient import TestClient

from scavenger.api import create_app
from scavenger.auth import SetupCode
from scavenger.integrations import docker
from scavenger.model import apps
from scavenger.model.store import Integration
from tests.test_api import PASSWORD
from tests.test_discovery import FakeNet, make_scanner

CONTAINERS = [
    {"Names": ["/photos"], "Image": "example/photos:v1@sha256:abc", "Command": "run --password=hunter2",
     "Labels": {"com.docker.compose.project": "media", "basicauth": "hunter2"}, "Mounts": [{"Source": "/hunter2"}],
     "Ports": [{"IP": "0.0.0.0", "PrivatePort": 80, "PublicPort": 8080, "Type": "tcp"},
               {"IP": "::", "PrivatePort": 80, "PublicPort": 8080, "Type": "tcp"},
               {"IP": "127.0.0.1", "PrivatePort": 9, "PublicPort": 9000, "Type": "tcp"},
               {"PrivatePort": 5432, "Type": "tcp"}]},
    {"Names": ["/app"], "Image": "sha256:0123", "Ports": None, "Labels": None}, {"Names": []}, "junk"]


class FakeHelper:
    def __init__(self):
        self.answers = {"/version": {"Version": "27.1"}, "/containers/json": CONTAINERS}
        self.refuse, self.hosts = False, []

    def __call__(self, r: httpx.Request) -> httpx.Response:
        assert r.method == "GET"  # read-only, always
        self.hosts.append(r.url.host)
        if self.refuse or r.url.path not in self.answers:
            return httpx.Response(403)
        return httpx.Response(200, json=self.answers[r.url.path])


@pytest.fixture
def env(tmp_path):
    sc = make_scanner(FakeNet())
    asyncio.run(sc.run_once())
    setup, fake = SetupCode(tmp_path), FakeHelper()
    c = TestClient(create_app(sc, setup, web_dir=tmp_path / "noweb", docker_transport=httpx.MockTransport(fake)),
                   base_url="http://scavenger.test")
    c.post("/api/v1/setup", json={"code": setup.get_or_create(), "name": "A", "username": "a", "password": PASSWORD})
    c.fake, c.sc = fake, sc
    c.pve = next(n["id"] for n in c.get("/api/v1/graph").json()["nodes"] if n["name"] == "pve1")
    return c


def connect(c):
    return c.post("/api/v1/integrations/docker", json={"entity_id": c.pve})


def test_connecting_shows_the_apps_and_keeps_no_secrets(env):
    r = connect(env)
    assert r.status_code == 200, r.text
    assert [(h["device"]["name"], h["apps"]) for h in r.json()["hosts"]] == [("pve1", 2)]
    home = env.get("/api/v1/home").json()
    assert home["apps"][env.pve]["apps"] == [
        {"name": "app", "image": "", "group": None, "ports": []},
        {"name": "photos", "image": "example/photos:v1", "group": "media",
         "ports": [{"port": 8080, "proto": "tcp", "local": False}, {"port": 9000, "proto": "tcp", "local": True}]}]
    assert next(n for n in home["graph"]["nodes"] if n["id"] == env.pve)["apps"] == 2
    assert home["connections"]["docker"] == {"count": 1, "error": False}
    with env.sc.engine.sessions() as s:
        assert "hunter2" not in json.dumps([r.state for r in docker.rows(s)])


def test_an_open_docker_is_refused_with_a_warning(env):
    env.fake.answers["/images/json"] = []
    r = connect(env)
    assert r.status_code == 400 and "take it over" in r.json()["detail"]
    assert env.get("/api/v1/integrations/docker").json() == {"hosts": []}


def test_other_answers_are_explained(env):
    env.fake.refuse = True
    assert "refused Scavenger" in connect(env).json()["detail"]
    env.fake.refuse, env.fake.answers = False, {"/version": ["x"], "/containers/json": {}}
    assert "isn't the Docker helper" in connect(env).json()["detail"]
    assert env.post("/api/v1/integrations/docker", json={"entity_id": "nope"}).status_code == 404


def test_one_connection_per_machine_and_disconnecting(env):
    connect(env)
    hosts = connect(env).json()["hosts"]
    assert len(hosts) == 1
    assert env.delete(f"/api/v1/integrations/docker/{hosts[0]['id']}").json() == {"hosts": []}


def test_a_failed_check_keeps_the_last_list_and_says_so(env):
    connect(env)
    env.fake.refuse = True
    h = env.post("/api/v1/integrations/docker/check").json()["hosts"][0]
    assert "refused" in h["error"] and h["apps"] == 2
    assert env.get("/api/v1/home").json()["connections"]["docker"]["error"] is True
    env.fake.refuse = False
    assert env.post("/api/v1/integrations/docker/check").json()["hosts"][0]["error"] is None


def test_only_home_addresses_are_ever_contacted(env):
    connect(env)
    assert set(env.fake.hosts) == {"10.20.0.10"}
    with env.sc.engine.sessions.begin() as s:
        from scavenger.model.store import Fact
        for f in s.query(Fact).filter_by(entity_id=env.pve, kind="address"):
            f.value = {"address": "203.0.113.9"}
    assert connect(env).status_code == 400
    env.post("/api/v1/integrations/docker/check")
    assert set(env.fake.hosts) == {"10.20.0.10"}


def test_the_command_allows_only_scavenger_and_two_questions(env, monkeypatch):
    monkeypatch.setattr(docker, "own_address", lambda ip: "10.20.0.5")
    cmd = env.get(f"/api/v1/integrations/docker/setup/{env.pve}").json()["command"]
    assert "-allowfrom=10.20.0.5 '-allowGET=(/version|/containers/json)'" in cmd
    for word in ("allowPOST", "0.0.0.0/0", "privileged"):
        assert word not in cmd


def test_public_addresses_name_the_app_they_lead_to():
    found = {"m": {"apps": [{"name": "photos", "ports": [{"port": 8080, "proto": "tcp", "local": False}]}]}}
    doors = [{"target": {"id": "m"}, "port": 8080}, {"target": {"id": "m"}, "port": 81}, {"target": None, "port": 8080}]
    apps.name_doors({"doors": doors}, found)
    assert [d["app"] for d in doors] == ["photos", None, None]
    apps.name_doors(None, found)


def test_everything_needs_a_login(env):
    connect(env)
    env.cookies.clear()
    for m, p in (("GET", ""), ("GET", f"/setup/{env.pve}"), ("POST", ""), ("POST", "/check"), ("DELETE", "/x")):
        assert env.request(m, "/api/v1/integrations/docker" + p, json={"entity_id": env.pve}).status_code == 401
    with env.sc.engine.sessions() as s:
        assert s.query(Integration).count() == 1


def test_a_changed_scavenger_address_is_explained(env, monkeypatch):
    monkeypatch.setattr(docker, "own_address", lambda ip: "10.20.0.5")
    connect(env)
    monkeypatch.setattr(docker, "own_address", lambda ip: "10.20.0.6")
    env.fake.refuse = True
    h = env.post("/api/v1/integrations/docker/check").json()["hosts"][0]
    assert "changed from 10.20.0.5 to 10.20.0.6" in h["error"]


def test_nothing_running_there_is_explained():
    def refuse(r):
        raise httpx.ConnectError("[Errno 111] Connection refused")
    with pytest.raises(docker.DockerError, match="Nothing is running there on port 2375"):
        docker.fetch("10.20.0.10", 2375, httpx.MockTransport(refuse))


def test_apps_that_guard_everything_else_are_recognised(env):
    def door(port):
        return {"target": {"id": "m"}, "port": port}
    found = {"m": {"apps": [{"name": "x", "image": image, "ports": [{"port": port, "proto": "tcp", "local": False}]}
                            for image, port in (("vaultwarden/server:latest", 1), ("portainer/portainer-ce", 2),
                                                ("example/photos", 3))]}}
    with env.sc.engine.sessions() as s:
        assert apps.powerful(s, door(1), found) == ("passwords", "Vaultwarden")
        assert apps.powerful(s, door("2"), found) == ("control", "Portainer")
        assert apps.powerful(s, door(3), found) is None and apps.powerful(s, {"target": None, "port": 1}, found) is None
        assert apps.powerful(s, door(None), found) is None


def test_a_public_password_manager_is_pointed_out(env, monkeypatch):
    env.fake.answers["/containers/json"] = [{"Names": ["/vw"], "Image": "vaultwarden/server", "Ports": [
        {"IP": "0.0.0.0", "PrivatePort": 80, "PublicPort": 8080, "Type": "tcp"}]}]
    connect(env)
    from scavenger.model import public
    d = {"label": "vault.example.com", "status": "healthy", "protection": "open", "port": 8080,
         "target": {"id": env.pve, "name": "pve1", "category": "server", "presence": "present"}}
    real = public.view
    monkeypatch.setattr(public, "view", lambda s, g, *a: {"doors": [d], "tunnels": [], "public": {}})
    found = env.get("/api/v1/home").json()["insights"]
    i = next(i for i in found if i["rule"] == "public-passwords")
    assert "vault.example.com" in i["explanation"] and i["dismiss"]
    assert "public-open" not in [x["rule"] for x in found]  # said once, not twice
    d["protection"] = "login"
    assert "public-passwords" not in [x["rule"] for x in env.get("/api/v1/home").json()["insights"]]
    monkeypatch.setattr(public, "view", real)
