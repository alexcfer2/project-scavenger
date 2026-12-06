"""M1 scenarios from docs/MODEL.md and the stack reviews, against the simulated lab."""

from sqlalchemy import func, select

from scavenger.model.engine import live_entities
from scavenger.model.graph import build_graph
from scavenger.model.identity import _canonical
from scavenger.model.observations import Identifier, IdType, Kind, Observation
from scavenger.model.presence import presence
from scavenger.model.store import Ambiguity, Decision, Fact, IdentifierRow, Relationship
from scavenger.sim.lab import CLUSTER, PROXMOX, SEGMENT


def entity_for(s, id_type: str, value: str, scope: str = "") -> str:
    row = s.scalars(select(IdentifierRow).where(IdentifierRow.type == id_type, IdentifierRow.value == value,
                                                IdentifierRow.scope == scope,
                                                IdentifierRow.active.is_(True))).first()
    assert row, f"no active {id_type}={value}"
    return _canonical(s, row.entity_id)


def node(graph: dict, eid: str) -> dict:
    return next(n for n in graph["nodes"] if n["id"] == eid)


def test_first_scan_builds_one_entity_per_device(h):
    h.scan()
    with h.sessions() as s:
        ents = live_entities(s)
        # 11 devices; pve1's two NICs are one device thanks to the Proxmox integration.
        assert len(ents) == 11
        pve1 = entity_for(s, "mac", "0C:11:22:00:00:10")
        assert entity_for(s, "mac", "0C:11:22:00:00:11") == pve1
        assert s.scalar(select(func.count()).select_from(Decision).where(Decision.kind == "merge")) == 1


def test_classification_from_ports_and_mdns(h):
    h.scan()
    with h.sessions() as s:
        g = build_graph(s, h.at(1))
        cat = {n["name"]: n["category"] for n in g["nodes"]}
        assert cat["pve1"] == "hypervisor"
        assert cat["printer"] == "printer"
        assert cat["nas"] == "nas"
        assert cat["homeassistant"] == "server"  # a guest
        assert cat["router"] == "router"
        camera = node(g, entity_for(s, "mac", "0C:33:44:00:00:30"))
        assert camera["category"] == "camera" and "RTSP" in camera["category_reason"]


def test_repeat_scan_extends_intervals_instead_of_adding_rows(h):
    h.scan()
    with h.sessions() as s:
        facts_before = s.scalar(select(func.count()).select_from(Fact))
    h.scan()
    h.scan()
    with h.sessions() as s:
        assert s.scalar(select(func.count()).select_from(Fact)) == facts_before
        nas = entity_for(s, "mac", "0C:11:22:00:00:20")
        f = s.scalars(select(Fact).where(Fact.entity_id == nas, Fact.key == "tcp/445")).one()
        assert f.times_seen == 3


def test_phone_with_randomised_mac_stays_one_device(h):
    h.scan()
    with h.sessions() as s:
        phone = entity_for(s, "hostname", "pixel-phone", SEGMENT.id)
    h.lab.change("phone", mac="DA:00:00:00:00:99")  # the phone rotated its private MAC
    h.scan()
    with h.sessions() as s:
        assert entity_for(s, "mac", "DA:00:00:00:00:99") == phone
        assert len(live_entities(s)) == 11


def test_same_hostname_on_two_devices_stays_two_devices(h):
    h.scan()
    with h.sessions() as s:
        a = entity_for(s, "mac", "DC:A6:32:00:00:60")
        b = entity_for(s, "mac", "DC:A6:32:00:00:61")
        assert a != b


def test_dhcp_reuses_an_address_for_a_new_device(h):
    h.scan()
    with h.sessions() as s:
        phone = entity_for(s, "hostname", "pixel-phone", SEGMENT.id)
    h.lab.remove("phone")
    from scavenger.sim.lab import Device
    h.lab.add(Device("laptop", "0C:99:00:00:00:01", "10.20.0.100", "laptop", ports=(22,)))
    h.scan()
    with h.sessions() as s:
        laptop = entity_for(s, "mac", "0C:99:00:00:00:01")
        assert laptop != phone
        # The address now belongs to the laptop; the port seen by IP-only TCP scan is the laptop's.
        assert entity_for(s, "ipv4", "10.20.0.100", SEGMENT.id) == laptop
        assert s.scalars(select(Fact).where(Fact.entity_id == laptop, Fact.key == "tcp/22")).first()
        old = s.scalars(select(Fact).where(Fact.entity_id == phone, Fact.key == "ipv4/10.20.0.100")).one()
        assert old.open is False


def test_vm_moving_hosts_moves_the_edge(h):
    h.scan()
    h.lab.change("homeassistant", host="pve2")
    h.scan()
    with h.sessions() as s:
        ha = entity_for(s, "proxmox_vmid", "101", CLUSTER)
        pve2 = entity_for(s, "integration_id", "pve-node/pve2", CLUSTER)
        links = s.scalars(select(Relationship).where(Relationship.dst == ha, Relationship.type == "HOSTS")).all()
        assert [r.src for r in links if r.open] == [pve2]
        assert len([r for r in links if not r.open]) == 1  # history kept
        g = build_graph(s, h.at(2))
        assert {"type": "HOSTS", "src": pve2, "dst": ha} in g["edges"]
        assert node(g, ha)["type"] == "guest"


def test_failed_scan_never_makes_a_device_absent(h):
    h.scan()
    for _ in range(4):
        h.scan(status="failed", skip=frozenset({"camera"}))
    with h.sessions() as s:
        cam = entity_for(s, "mac", "0C:33:44:00:00:30")
        p = presence(s, cam, h.at(5))
        assert p.state == "present" and p.misses == 0


def test_absent_only_after_three_successful_misses(h):
    h.scan()
    h.lab.change("camera", online=False)
    h.scan()
    h.scan()
    with h.sessions() as s:
        cam = entity_for(s, "mac", "0C:33:44:00:00:30")
        assert presence(s, cam, h.at(3)).state == "present"  # missed 2: not yet absent
    h.scan()
    with h.sessions() as s:
        assert presence(s, cam, h.at(4)).state == "absent"


def test_stale_when_scans_stop_working(h):
    h.scan()
    with h.sessions() as s:
        nas = entity_for(s, "mac", "0C:11:22:00:00:20")
        assert presence(s, nas, h.at(1) + __import__("datetime").timedelta(days=3)).state == "stale"


def test_presence_unknown_without_covering_method(h):
    h.n += 1
    h.engine.start_run("r", h.at(1))
    h.engine.ingest([Observation(collector="dns", run="r", observed_at=h.at(1),
                                 scope=SEGMENT, subject=[Identifier(type=IdType.IPV4, value="10.20.0.200",
                                                                    scope=SEGMENT.id)],
                                 kind=Kind.NAME, data={"name": "mystery"})])
    with h.sessions() as s:
        e = entity_for(s, "ipv4", "10.20.0.200", SEGMENT.id)
        assert presence(s, e, h.at(1)).state == "unknown"  # no successful sweep covered it


def test_conflicting_authoritative_ids_are_never_merged(h):
    h.scan()
    # A second VM reports the Home Assistant VM's MAC: a clone. Must not merge two VMIDs.
    obs = Observation(collector="proxmox", run="x", observed_at=h.at(2), scope=PROXMOX,
                      subject=[Identifier(type=IdType.PROXMOX_VMID, value="102", scope=CLUSTER),
                               Identifier(type=IdType.MAC, value="0C:24:11:00:01:01")],
                      kind=Kind.GUEST, data={"name": "clone"})
    res = h.engine.ingest([obs])
    assert res[0].ambiguous
    with h.sessions() as s:
        assert s.scalar(select(func.count()).select_from(Ambiguity)) == 1
        assert not s.scalars(select(IdentifierRow).where(IdentifierRow.value == "102")).first()


def test_graph_names_and_edges(h):
    h.scan()
    with h.sessions() as s:
        g = build_graph(s, h.at(1))
        names = {n["name"] for n in g["nodes"]}
        assert {"router", "pve1", "pve2", "homeassistant", "nas", "printer"} <= names
        assert all(n["presence"] == "present" for n in g["nodes"])
        assert sum(1 for e in g["edges"] if e["type"] == "HOSTS") == 1


def test_file_database_uses_wal(tmp_path):
    from tests.conftest import Harness
    db = tmp_path / "scavenger.db"
    h = Harness(f"sqlite:///{db}")
    h.scan()
    with h.sessions() as s:
        assert s.connection().exec_driver_sql("PRAGMA journal_mode").scalar() == "wal"
    h2 = Harness(f"sqlite:///{db}")  # reopen: data persisted
    with h2.sessions() as s:
        assert len(live_entities(s)) == 11


def test_device_heard_on_mdns_before_arp_becomes_one_device(h):
    from scavenger.sim.lab import SEGMENT as SEG
    ip = [Identifier(type=IdType.IPV4, value="10.20.0.20", scope=SEG.id)]
    h.engine.start_run("early", h.at(0))
    h.engine.ingest([Observation(collector="mdns", run="early", observed_at=h.at(0), scope=SEG, subject=ip,
                                 kind=Kind.MDNS_SERVICE, data={"type": "_smb._tcp", "name": "nas"})])
    h.scan()
    with h.sessions() as s:
        assert len(live_entities(s)) == 11  # the mDNS-only entity was adopted, not duplicated
        nas = entity_for(s, "mac", "0C:11:22:00:00:20")
        assert s.scalars(select(Fact).where(Fact.entity_id == nas, Fact.kind == "mdns_service")).first()


def test_nas_with_surveillance_port_is_a_nas_not_a_camera(h):
    h.lab.change("nas", ports=(80, 443, 445, 554, 5000))
    h.scan()
    with h.sessions() as s:
        g = build_graph(s, h.at(1))
        assert node(g, entity_for(s, "mac", "0C:11:22:00:00:20"))["category"] == "nas"


def test_mqtt_broker_is_a_server_but_a_bare_mqtt_device_is_iot(h):
    h.lab.change("pi-a", ports=(22, 1883, 8080))
    h.scan()
    with h.sessions() as s:
        g = build_graph(s, h.at(1))
        assert node(g, entity_for(s, "mac", "DC:A6:32:00:00:60"))["category"] == "server"
        assert node(g, entity_for(s, "mac", "0C:77:88:00:00:70"))["category"] == "iot_other"


def test_insights_on_the_simulated_lab(h):
    from scavenger.model.insights import insights, next_steps, summarise
    from scavenger.sim.lab import Device
    h.lab.add(Device("old-switch", "0C:AB:CD:00:00:90", "10.20.0.90", "old-switch", ports=(23, 80)))
    h.scan()
    with h.sessions.begin() as s:
        g = build_graph(s, h.at(1))
        found = {i["rule"]: i for i in insights(s, g, limit=10)}
        assert found["legacy-telnet"]["level"] == "action"
        assert list(found)[0] == "legacy-telnet"  # most important first
        assert "router" in found["admin-without-https"]["title"]
        assert "smart-devices-with-servers" in found
        assert summarise(s, g)["devices"] == 12
        assert {st["id"] for st in next_steps(g)} >= {"connect-router", "connect-proxmox", "design"}
    h.lab.add(Device("newcomer", "0C:AB:CD:00:00:91", "10.20.0.91", "newcomer"))
    h.scan()
    with h.sessions.begin() as s:
        g = build_graph(s, h.at(2))
        new = next(i for i in insights(s, g, limit=10) if i["rule"] == "new-devices")
        assert new["title"] == "1 new device since the last scan"


def test_hostname_hints_when_ports_say_little(h):
    from scavenger.sim.lab import Device
    h.lab.add(Device("pve-quiet", "0C:AB:CD:00:00:92", "10.20.0.92", "proxmox"))  # firewalled: no ports
    h.scan()
    with h.sessions.begin() as s:
        n = node(build_graph(s, h.at(1)), entity_for(s, "mac", "0C:AB:CD:00:00:92"))
        assert n["category"] == "hypervisor" and "name" in n["category_reason"]


def test_machine_made_names_are_not_shown():
    from scavenger.model.graph import is_useful_name, tidy
    assert not is_useful_name("85695cd6ecb849789184b41c25f9e04f-hap.local")
    assert not is_useful_name("3f2504e0-4f89-11d3-9a0c-0305e82c3301")
    assert is_useful_name("homeassistant.localdomain") and tidy("nas.lan") == "nas"


def test_link_speed_parsing():
    from scavenger.integrations.router_sync import link_speed
    assert [link_speed(m) for m in ("2500Base-T <full-duplex>", "100baseTX <full-duplex>", "1000baseT",
                                    "10Gbase-SR", None, "autoselect")] == [2500, 100, 1000, 10000, None, None]
