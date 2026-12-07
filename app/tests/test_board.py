"""The drawing board: adding, moving, connecting and removing things in the design by hand."""

import pytest

from scavenger.model import board as boards
from tests.test_design import env  # noqa: F401
from tests.test_discovery import SEG

SW, VLAN = "new:switch-1", "new:cameras-1"


@pytest.fixture
def c(env):  # noqa: F811
    env[0].post("/api/v1/design/adopt")
    return env[0]


def drawn(c):
    """The board as the page would send it back, everything given a place."""
    b = c.get("/api/v1/design/board").json()
    for i, n in enumerate([*b["networks"], *b["items"], b["internet"]]):
        n["x"], n["y"] = (n["x"] if n["x"] is not None else i * 10), (n["y"] if n["y"] is not None else 5)
    return {k: b[k] for k in ("version", "networks", "items", "links", "internet")}


def save(c, b):
    return c.put("/api/v1/design/board", json=b)


def item(b, name):
    return next(i for i in b["items"] if i["name"] == name)


def new(i, name, category="switch", network=None, status="have"):
    return {"id": i, "name": name, "category": category, "network": network, "status": status, "x": 1, "y": 2}


def cameras():
    return {"id": VLAN, "name": "Cameras", "vlan": 30, "role": "iot", "x": 500, "y": 5}


def test_needs_a_design_first(env):  # noqa: F811
    assert env[0].get("/api/v1/design/board").status_code == 404


def test_starts_from_todays_network_and_saving_it_unchanged_changes_nothing(c):
    before = c.get("/api/v1/design").json()["findings"]
    b = drawn(c)
    assert len(b["items"]) == 4 and [n["id"] for n in b["networks"]] == [SEG.scope_id]
    assert any(SEG.scope_id in x for x in b["links"])
    d = save(c, b).json()
    assert d["version"] == 2 and d["findings"] == before
    again = drawn(c)
    assert {**again, "version": 1} == b


def test_a_switch_scavenger_cannot_see_is_added_and_connected(c):
    b = drawn(c)
    pve = item(b, "pve1")["id"]
    b["items"].append(new(SW, "Desk switch"))
    b["links"] += [["internet", SW], [SW, pve], [pve, SW], [SW, SW], [SW, "nobody"]]
    d = save(c, b).json()
    assert not [f for f in d["findings"] if "Desk switch" in f["title"]]  # it's there; nothing to report
    links = drawn(c)["links"]
    assert [x for x in links if SW in x] == [["internet", SW], [SW, pve]]  # no repeats, loops or loose ends


def test_something_planned_is_a_to_do_until_done(c):
    b = drawn(c)
    b["items"].append(new(SW, "New switch", status="plan"))
    f = next(f for f in save(c, b).json()["findings"] if f["state"] == "plan")
    assert f["title"] == "Add New switch"
    d = c.post("/api/v1/design/act", json={"key": f["key"], "action": "done"}).json()
    assert not [x for x in d["findings"] if x["state"] == "plan"]


def test_an_empty_vlan_then_a_device_dragged_into_it(c):
    b = drawn(c)
    b["networks"].append(cameras())
    cam = item(b, "10.20.0.30")
    cam["network"] = VLAN
    found = {f["key"]: f for f in save(c, b).json()["findings"]}
    assert found[f"build:{VLAN}"]["title"] == "Create the network Cameras"
    assert found[f"misplaced:{cam['id']}"]["explanation"] == "Your design has it on Cameras."
    assert item(drawn(c), "10.20.0.30")["network"] == VLAN
    assert c.post("/api/v1/design/act", json={"key": f"build:{VLAN}", "action": "done"}).status_code == 422


def test_a_drawn_vlan_becomes_the_real_one_when_it_appears():
    data = {"networks": {VLAN: {"role": "iot", "name": "Cameras", "vlan": 30}}, "links": [["gw", VLAN]],
            "devices": {"cam": {"network": VLAN}}, "board": {VLAN: [1, 2, None], "cam": [3, 4, VLAN]}}
    real = {"scope": "seg:10.30.0.0/24", "vlan": "30"}
    assert boards.match(data["networks"][VLAN], [{"scope": "x", "vlan": None}, real], data["networks"]) == real
    boards.built(data, VLAN, real["scope"])
    assert VLAN not in str(data)
    assert data["networks"][real["scope"]] == {"role": "iot"} and data["devices"]["cam"]["network"] == real["scope"]


def test_removing_a_device_means_it_should_not_be_there(c):
    b = drawn(c)
    gone = item(b, "10.20.0.30")
    b["items"].remove(gone)
    assert any(f["key"] == f"unexpected:{gone['id']}" for f in save(c, b).json()["findings"])
    spare = c.get("/api/v1/design/board").json()["spare"]
    assert [x["id"] for x in spare] == [gone["id"]]


def test_removing_a_network_and_taking_it_back(c):
    b = drawn(c)
    b["networks"] = []
    for i in b["items"]:
        i["network"] = None
    key = f"network:{SEG.scope_id}"
    assert any(f["key"] == key for f in save(c, b).json()["findings"])
    d = c.post("/api/v1/design/act", json={"key": key, "action": "add"}).json()
    assert not [f for f in d["findings"] if f["key"] == key]


def test_an_ignored_move_is_reported_again_after_moving_it_again(c):
    b = drawn(c)
    b["networks"] += [cameras(), {**cameras(), "id": "new:other-1", "name": "Other"}]
    cam = item(b, "10.20.0.30")
    cam["network"] = VLAN
    save(c, b)
    key = f"misplaced:{cam['id']}"
    d = c.post("/api/v1/design/act", json={"key": key, "action": "ignore"}).json()
    assert key not in [f["key"] for f in d["findings"]]
    b = drawn(c)
    item(b, "10.20.0.30")["network"] = "new:other-1"
    assert key in [f["key"] for f in save(c, b).json()["findings"]]


def test_a_stale_or_invalid_board_is_refused(c):
    b = drawn(c)
    assert save(c, {**b, "version": 99}).status_code == 409
    for change in ({"items": [new("made-up", "X")]}, {"items": [new(SW, "X", category="spaceship")]},
                   {"items": [new(SW, "X", network="nowhere")]}, {"networks": [{**cameras(), "id": "nowhere"}]},
                   {"networks": [{**cameras(), "vlan": 5000}]}, {"networks": [{**cameras(), "role": "x"}]},
                   {"internet": {"x": 1e9, "y": 0}}):
        assert save(c, {**b, **change}).status_code == 422, change
    assert c.get("/api/v1/design").json()["version"] == 1


def test_what_you_have_is_on_the_map_with_its_cables_and_speeds(c):
    assert c.get("/api/v1/home").json()["drawn"] == {"items": [], "links": []}
    b = drawn(c)
    pve = item(b, "pve1")["id"]
    b["items"] += [new(SW, "Desk switch", network=SEG.scope_id), new("new:later-1", "Later", status="plan")]
    b["links"] = [["internet", SW], [SW, pve, 2500], [SW, "new:later-1"]]
    assert save(c, b).status_code == 200
    d = c.get("/api/v1/home").json()["drawn"]
    assert [(i["name"], i["network"]) for i in d["items"]] == [("Desk switch", SEG.scope_id)]
    assert d["links"] == [["internet", SW], [SW, pve, 2500]]  # nothing to what isn't there yet
    assert drawn(c)["links"] == b["links"]
    assert save(c, {**drawn(c), "links": [[SW, pve, 0]]}).status_code == 422
