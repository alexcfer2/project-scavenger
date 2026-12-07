"""A NAS over SNMPv3: what it says, what's worth mentioning, and passwords kept secret."""

import asyncio
import json

import pytest
from fastapi.testclient import TestClient

from scavenger.api import create_app
from scavenger.auth import SetupCode
from scavenger.integrations import nas
from scavenger.integrations.nas import IF, IFX, IP, STORE, SYN, SYS
from scavenger.model import storage
from scavenger.vault import Vault
from tests.test_api import PASSWORD
from tests.test_discovery import SEG, FakeNet, make_scanner

MAC = b"\x02\x00\x00\x00\x00\x01"


def values():
    v = {f"{SYS}.5.0": b"box", f"{SYN}.1.1.0": 1, f"{SYN}.1.2.0": 41, f"{SYN}.1.5.1.0": b"DS000+",
         f"{SYN}.1.5.3.0": b"DSM 7.2", f"{SYN}.1.5.4.0": 2,
         f"{SYN}.2.1.1.2.0": b"Disk 1", f"{SYN}.2.1.1.3.0": b"Example", f"{SYN}.2.1.1.5.0": 1, f"{SYN}.2.1.1.6.0": 35,
         f"{SYN}.3.1.1.2.0": b"Volume 1", f"{SYN}.3.1.1.3.0": 1, f"{IP}.2.10.20.0.10": 5}
    for i, (name, kind, mac, up, mbit) in enumerate([
            (b"lo", 24, b"", 1, 10), (b"eth0", 6, MAC, 1, 1000), (b"eth1", 6, MAC, 2, 65535),
            (b"docker0", 6, MAC, 1, 0),
            (b"ovs_eth0", 6, MAC, 1, 1000), (b"bond0", 6, MAC, 1, 2000)], 1):
        v |= {f"{IFX}.1.{i}": name, f"{IF}.3.{i}": kind, f"{IF}.6.{i}": mac, f"{IF}.8.{i}": up, f"{IFX}.15.{i}": mbit}
    for i, (name, size, used) in enumerate([(b"/volume1", -1000, 2**31), (b"Physical memory", 100, 99),
                                          (b"/tmp", 9, 9)]):
        v |= {f"{STORE}.3.{i}": name, f"{STORE}.4.{i}": 4096, f"{STORE}.5.{i}": size, f"{STORE}.6.{i}": used}
    return v


@pytest.fixture
def env(tmp_path):
    sc = make_scanner(FakeNet())
    asyncio.run(sc.run_once())
    setup, calls = SetupCode(tmp_path), []

    class State:
        data, error = values(), None

    def reader(ip, port, cred):
        calls.append((ip, port, cred))
        if State.error:
            raise State.error
        return State.data
    c = TestClient(create_app(sc, setup, web_dir=tmp_path / "noweb", vault=Vault(tmp_path / "k"), nas_reader=reader),
                   base_url="http://scavenger.test")
    c.post("/api/v1/setup", json={"code": setup.get_or_create(), "name": "A", "username": "a", "password": PASSWORD})
    c.fake, c.calls, c.sc = State, calls, sc
    c.box = next(n["id"] for n in c.get("/api/v1/graph").json()["nodes"] if n["name"] == "pve1")
    return c


def connect(c, **kw):
    return c.post("/api/v1/integrations/nas", json={"entity_id": c.box, "user": "scavenger", "auth": "first-secret",
                                                    "privacy": "second-secret", **kw})


def test_reading_a_synology():
    r = nas.report(values())
    assert (r["model"], r["version"], r["update"], r["temperature"]) == ("Synology DS000+", "DSM 7.2", False, 41)
    assert r["ports"] == [{"nic": "eth0", "used": True, "speed_mbit": 1000, "addresses": ["10.20.0.10"]},
                          {"nic": "eth1", "used": False, "speed_mbit": None, "addresses": []}]
    assert r["volumes"] == [{"name": "volume1", "total_gb": 17592, "used": 50}]  # sizes past 8 TB wrap round
    assert r["pools"] == [{"name": "Volume 1", "state": "ok"}] and r["disks"][0]["state"] == "ok"
    with pytest.raises(nas.NasError):
        nas.report({})
    assert nas.report({f"{SYS}.5.0": b"other-make"})["model"] is None  # no Synology parts: no harm


def test_problems_are_put_plainly():
    v = values() | {f"{SYN}.3.1.1.3.0": 11, f"{SYN}.2.1.1.5.0": 5, f"{STORE}.5.0": 100, f"{STORE}.6.0": 95}
    found = storage.problems(nas.report(v))
    assert [(a, b) for a, b, _ in found] == [("action", "has a storage problem (Volume 1)"),
                                            ("action", "says Disk 1 is failing"), ("worth_a_look", "is 95% full")]
    assert storage.problems(nas.report(values())) == [] == storage.problems({})


def test_connecting(env):
    r = connect(env)
    assert r.status_code == 200, r.text
    assert r.json()["hosts"][0]["model"] == "Synology DS000+" and "secret" not in r.text
    assert env.calls[0][:2] == ("10.20.0.10", 161)
    home = env.get("/api/v1/home").json()
    assert home["nics"][env.box][0] == {"nic": "eth0", "wan": False, "used": True, "speed_mbit": 1000,
                                        "scopes": [SEG.scope_id]}
    hw = env.get(f"/api/v1/devices/{env.box}").json()["hardware"]
    assert hw["system"]["model"] == "Synology DS000+" and hw["volumes"][0]["used"] == 50
    with env.sc.engine.sessions() as s:
        row = nas.rows(s)[0]
        assert "secret" not in row.secret + json.dumps(row.state)
    assert len(connect(env).json()["hosts"]) == 1
    env.fake.data = values() | {f"{SYN}.3.1.1.3.0": 12}
    env.post("/api/v1/integrations/nas/check")
    assert "pve1 has a storage problem (Volume 1)" in [i["title"] for i in env.get("/api/v1/home").json()["insights"]]
    nid = r.json()["hosts"][0]["id"]
    assert env.delete(f"/api/v1/integrations/nas/{nid}").json() == {"hosts": []}


def test_failures_are_explained_and_never_repeat_a_password(env):
    for problem, said in (("No SNMP response received before timeout", "didn't answer"),
                          ("Unknown USM user", "user name"), ("Wrong SNMP PDU digest", "first password"),
                          ("Ciphering services not available or ciphertext is broken", "privacy password")):
        env.fake.error = nas.NasError(nas.explain(problem))
        assert said in connect(env).json()["detail"]
    env.fake.error = RuntimeError("first-secret leaked")
    r = connect(env)
    assert r.status_code == 400 and "first-secret" not in r.text
    assert connect(env, auth="short").status_code == 422
    env.fake.error = None
    connect(env)
    env.fake.error = TimeoutError()
    h = env.post("/api/v1/integrations/nas/check").json()["hosts"][0]
    assert "didn't answer" in h["error"] and h["model"]  # the last good answer is kept


def test_everything_needs_a_login(env):
    env.cookies.clear()
    for m, p in (("GET", ""), ("POST", ""), ("POST", "/check"), ("DELETE", "/x")):
        assert env.request(m, "/api/v1/integrations/nas" + p, json={}).status_code == 401
