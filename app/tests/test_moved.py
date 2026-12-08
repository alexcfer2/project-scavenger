"""A device that moves to another network is shown where it is, not where it was."""

import asyncio
import datetime as dt

import pytest

from scavenger.model.graph import build_graph
from scavenger.model.store import Fact, IdentifierRow, now
from tests.test_discovery import SEG, FakeNet, make_scanner

VLAN = "router:vlan30:10.30.0.0/24"


@pytest.fixture
def lab():
    sc = make_scanner(FakeNet())
    asyncio.run(sc.run_once())
    return sc.engine.sessions


def where(sessions, name="pve1"):
    with sessions() as s:
        return next(n for n in build_graph(s)["nodes"] if n["name"] == name)["networks"]


def seen(sessions, scope, hours_ago, name="pve1"):
    """It was last seen on this network that long ago."""
    with sessions.begin() as s:
        eid = next(n for n in build_graph(s)["nodes"] if n["name"] == name)["id"]
        t = now() - dt.timedelta(hours=hours_ago)
        f = s.query(Fact).filter_by(entity_id=eid, kind="host_seen", scope=scope).first()
        if f is None:
            f = Fact(entity_id=eid, kind="host_seen", key="presence", value={}, scope=scope, first_seen=t, last_run="x",
                     sources=["x"], last_seen=t)
            s.add(f)
        f.last_seen = t
        return eid


def test_it_moves_after_a_couple_of_scans(lab):
    seen(lab, SEG.scope_id, 1)
    seen(lab, VLAN, 0)
    assert where(lab) == sorted([SEG.scope_id, VLAN])  # too soon to say
    seen(lab, SEG.scope_id, 3)
    assert where(lab) == [VLAN]
    seen(lab, SEG.scope_id, 0)
    seen(lab, VLAN, 5)
    assert where(lab) == [SEG.scope_id]  # and back


def test_several_network_cards_get_the_benefit_of_the_doubt(lab):
    eid = seen(lab, SEG.scope_id, 3)
    seen(lab, VLAN, 0)
    with lab.begin() as s:
        s.add(IdentifierRow(entity_id=eid, type="mac", value="0C:11:22:00:00:99", scope="", active=True,
                            strength="strong", first_seen=now(), last_seen=now(), source="x"))
    assert where(lab) == sorted([SEG.scope_id, VLAN])
    seen(lab, SEG.scope_id, 30)
    assert where(lab) == [VLAN]


def test_a_quiet_device_stays_where_it_was_last_seen(lab):
    seen(lab, SEG.scope_id, 100)
    assert where(lab) == [SEG.scope_id]
    seen(lab, "proxmox", 0)  # Proxmox listing it says nothing about where it's plugged in
    assert where(lab) == sorted([SEG.scope_id, "proxmox"])


def test_the_router_is_on_every_network(lab):
    seen(lab, VLAN, 100, "router")
    assert where(lab, "router") == sorted([SEG.scope_id, VLAN])
