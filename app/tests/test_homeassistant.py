"""The parts of the Home Assistant integration that don't need Home Assistant."""

import importlib.util
import json
from pathlib import Path

import pytest

import scavenger

HERE = Path(__file__).resolve().parents[2] / "custom_components" / "scavenger"


def load(name):
    spec = importlib.util.spec_from_file_location(f"ha_{name}", HERE / f"{name}.py")
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


def item(key):
    return {"key": key, "title": f"t-{key}", "explanation": f"e-{key}", "kind": "x"}


def run(steps):
    """steps: (when, [differences], [alerts]). Returns the messages of each."""
    known, out = None, []
    for when, d, a in steps:
        items = {"difference": [item(x) for x in d], "alert": [item(x) for x in a]}
        known, msgs = load("changes").compare(known, items, when)
        known = json.loads(json.dumps(known))  # it's saved and loaded between restarts
        out.append([(m["type"], m["title"]) for m in msgs])
    return out


def test_only_news_is_told_and_only_once():
    assert run([(0, ["a"], ["x"]), (300, ["a"], ["x"]), (600, ["a", "b"], ["x"]), (900, ["a", "b"], ["x", "y"])]) == [
        [], [], [("difference", "t-b")], [("alert", "t-y")]]


def test_things_that_go_away_are_told_but_coming_and_going_is_not():
    assert run([(0, ["a"], []), (300, [], []), (600, ["a"], []), (900, [], []), (900 + 7 * 3600, ["a"], [])]) == [
        [], [("difference_resolved", "t-a")], [], [("difference_resolved", "t-a")], [("difference", "t-a")]]


def test_many_at_once_is_one_message():
    assert run([(0, [], []), (300, list("abcde"), []), (600, [], [])]) == [
        [], [("difference", "5 new differences from your design")],
        [("difference_resolved", "5 differences from your design resolved")]]


def test_its_version_is_scavengers():
    assert json.loads((HERE / "manifest.json").read_text())["version"] == scavenger.__version__


def test_codes_are_checked():
    pytest.importorskip("aiohttp")
    import base64
    c = load("client")

    def code(**kw):
        body = {"url": "https://10.0.0.5:8089", "key": "k", "cert": "ab" * 32} | kw
        return "scavenger-" + base64.urlsafe_b64encode(json.dumps(body).encode()).decode().rstrip("=")
    got = c.unpack(" " + code()[:30] + "\n" + code()[30:] + " ")
    assert got == {"url": "https://10.0.0.5:8089", "key": "k", "cert": "ab" * 32}
    for bad in ("", "hello", "scavenger-!!!!", code(url="ftp://x"), code(url="https://x/path"), code(key=3),
                code(cert="zz"), code(cert="ab")):
        with pytest.raises(c.BadCode):
            c.unpack(bad)
