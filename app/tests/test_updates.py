"""Version check: only when asked, never overstated, and the published number always matches the code."""

import datetime as dt
import tomllib
from pathlib import Path

import httpx
import pytest
from fastapi.testclient import TestClient

from scavenger import __version__, updates
from scavenger.api import create_app
from scavenger.auth import SetupCode
from scavenger.model.store import open_store
from scavenger.updates import Updates
from tests.test_api import PASSWORD
from tests.test_discovery import FakeNet, make_scanner

ROOT = Path(__file__).resolve().parents[2]
LOG = "# Changelog\n\n## 1.10.0 - 2030-01-02\n\n- Newest\n- <b>bold</b>\n\n## 1.9.0\n\n- Middle\n\n## 1.2.0\n\n- Old\n"


class FakeGitHub:
    def __init__(self, text=LOG, status=200):
        self.text, self.status, self.calls = text, status, []

    def __call__(self, r: httpx.Request) -> httpx.Response:
        self.calls.append(r)
        return httpx.Response(self.status, text=self.text)


def make(fake, running="1.9.0", sessions=None):
    return Updates(sessions or open_store(), httpx.MockTransport(fake), running)


def test_the_code_package_and_changelog_agree_on_the_version():
    released = updates.parse((ROOT / "CHANGELOG.md").read_text())
    assert released[0]["version"] == __version__ and released[0]["changes"]
    assert tomllib.loads((ROOT / "app" / "pyproject.toml").read_text())["project"]["version"] == __version__


@pytest.mark.parametrize(("running", "state", "new"), [
    ("1.9.0", "update", ["1.10.0"]), ("1.2.0", "update", ["1.10.0", "1.9.0"]),  # 1.10 is newer than 1.9
    ("1.10.0", "current", []), ("2.0.0", "ahead", [])])
def test_compares_versions_as_numbers(running, state, new):
    u = make(FakeGitHub(), running)
    assert u.status()["state"] == "unknown"  # never claims to be up to date before looking
    u.check()
    st = u.status()
    assert (st["state"], [r["version"] for r in st["new"]]) == (state, new)


def test_sends_nothing_about_this_installation():
    fake = FakeGitHub()
    make(fake).check()
    r = fake.calls[0]
    assert len(fake.calls) == 1 and r.method == "GET" and str(r.url) == updates.URL and not r.content
    assert r.headers["user-agent"] == "Scavenger" and "1.9.0" not in str(r.headers)


def test_automatic_checks_are_off_until_switched_on_and_daily():
    sessions = open_store()
    u = make(FakeGitHub(), sessions=sessions)
    assert u.due() is False and u.status()["auto"] is False
    u.set_auto(True)
    assert u.due() is True
    u.check()
    again = make(FakeGitHub(), sessions=sessions)  # after a restart
    assert again.due() is False
    assert again.due(dt.datetime.now(dt.UTC) + dt.timedelta(hours=25)) is True


@pytest.mark.parametrize("fake", [FakeGitHub(status=404), FakeGitHub("nonsense"), FakeGitHub("x" * 300_000)])
def test_a_failed_check_keeps_the_last_answer_and_waits_a_day(fake):
    sessions = open_store()
    make(FakeGitHub(), sessions=sessions).check()
    u = make(fake, sessions=sessions)
    u.set_auto(True)
    u.check()
    st = u.status()
    assert st["error"] and st["state"] == "update" and st["latest"] == "1.10.0" and u.due() is False


def test_unreachable():
    def down(_):
        raise httpx.ConnectError("x")
    u = make(down)
    u.check()
    assert "reach GitHub" in u.status()["error"] and u.status()["state"] == "unknown"


def test_api(tmp_path):
    sc, setup, fake = make_scanner(FakeNet()), SetupCode(tmp_path), FakeGitHub()
    c = TestClient(create_app(sc, setup, web_dir=tmp_path / "noweb", updates=make(fake, sessions=sc.engine.sessions)),
                   base_url="http://scavenger.test")
    assert c.get("/api/v1/version").status_code == 401 and c.post("/api/v1/version/check").status_code == 401
    c.post("/api/v1/setup", json={"code": setup.get_or_create(), "name": "A", "username": "a", "password": PASSWORD})
    assert c.get("/api/v1/home").json()["version"] == {"running": "1.9.0", "update": False}
    assert fake.calls == []  # looking at the page never contacts GitHub
    assert c.post("/api/v1/version/check").json()["state"] == "update"
    assert c.get("/api/v1/home").json()["version"] == {"running": "1.9.0", "update": True}
    c.post("/api/v1/version/check")
    assert len(fake.calls) == 1  # pressing it again straight away uses the answer it has
    assert c.patch("/api/v1/version", json={"auto": True}).json()["auto"] is True
