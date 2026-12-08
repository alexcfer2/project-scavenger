"""Connecting OPNsense: key file, encrypted storage, certificate pinning helpers, permission check."""

import asyncio
import base64
import datetime as dt
import stat

import httpx
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from scavenger.api import create_app
from scavenger.auth import SetupCode
from scavenger.integrations import opnsense
from scavenger.model.store import Integration
from scavenger.vault import Vault
from tests.test_api import PASSWORD
from tests.test_discovery import FakeNet, make_scanner

KEY, SECRET = "k3y-abc", "s3cret-xyz"


def fake_opnsense(request: httpx.Request) -> httpx.Response:
    auth = request.headers.get("authorization", "")
    if auth != "Basic " + base64.b64encode(f"{KEY}:{SECRET}".encode()).decode():
        return httpx.Response(401)
    assert request.method == "GET"  # read-only, always
    return {
        "/api/diagnostics/interface/getArp": httpx.Response(403, json={"message": "forbidden"}),  # old name
        "/api/diagnostics/interface/get_arp": httpx.Response(200, json=[]),  # newer OPNsense checks this one
        "/api/interfaces/overview/interfacesInfo": httpx.Response(200, json={"rows": []}),
        "/api/routes/gateway/status": httpx.Response(403, json={"message": "forbidden"}),
        "/api/kea/leases4/search": httpx.Response(200, json={"rows": []}),
    }.get(request.url.path, httpx.Response(404))


@pytest.fixture
def client(tmp_path):
    sc = make_scanner(FakeNet())
    asyncio.run(sc.run_once())
    setup = SetupCode(tmp_path)
    app = create_app(sc, setup, web_dir=tmp_path / "noweb", vault=Vault(tmp_path / "keys" / "master.key"),
                     opnsense_transport=httpx.MockTransport(fake_opnsense))
    c = TestClient(app, base_url="http://scavenger.test")
    c.post("/api/v1/setup", json={"code": setup.get_or_create(), "name": "A", "username": "a", "password": PASSWORD})
    c.sessions = sc.engine.sessions
    c.tmp = tmp_path
    return c


def test_key_file_is_parsed():
    assert opnsense.parse_key_file(f"key={KEY}\nsecret={SECRET}\n") == (KEY, SECRET)
    with pytest.raises(opnsense.OPNsenseError):
        opnsense.parse_key_file("hello")


def test_urls_are_normalised_and_checked():
    assert opnsense.normalise_url("10.0.0.1:8443/") == "https://10.0.0.1:8443"
    for bad in ("https://10.0.0.1/ui/login", "ftp://x", "https://169.254.169.254"):
        with pytest.raises(opnsense.OPNsenseError):
            opnsense.normalise_url(bad)


def test_vault_encrypts_with_a_separate_key_file(tmp_path):
    v = Vault(tmp_path / "keys" / "master.key")
    blob = v.encrypt({"secret": SECRET}, "opnsense")
    assert SECRET not in blob and v.decrypt(blob, "opnsense") == {"secret": SECRET}
    assert stat.S_IMODE((tmp_path / "keys" / "master.key").stat().st_mode) == 0o600
    with pytest.raises(Exception):  # noqa: B017  bound to its purpose: can't be decrypted as something else
        v.decrypt(blob, "proxmox")
    with pytest.raises(Exception):  # noqa: B017  another installation's key can't read it
        Vault(tmp_path / "other.key").decrypt(blob, "opnsense")


def test_connect_checks_permissions_and_stores_the_key_encrypted(client):
    before = client.get("/api/v1/home").json()["next_steps"]
    assert next(s for s in before if s["id"] == "connect-router")["available"] is True
    r = client.post("/api/v1/integrations/opnsense", json={"url": "https://router.test", "key": KEY, "secret": SECRET})
    assert r.status_code == 200, r.text
    st = r.json()
    assert st["connected"] and st["url"] == "https://router.test"
    caps = {k: v["status"] for k, v in st["capabilities"].items()}
    assert caps == {"arp": "ok", "interfaces": "ok", "gateways": "forbidden", "system": "unavailable", "leases": "ok"}
    assert st["capabilities"]["gateways"]["privilege"] == "Status: Gateways"  # tells the user what to add
    assert SECRET not in r.text and SECRET not in client.get("/api/v1/integrations/opnsense").text
    with client.sessions() as s:
        row = s.scalars(select(Integration)).one()
        assert SECRET not in row.secret and KEY not in row.secret
        assert Vault(client.tmp / "keys" / "master.key").decrypt(row.secret, "opnsense")["secret"] == SECRET
    after = client.get("/api/v1/home").json()["next_steps"]
    assert "connect-router" not in [s["id"] for s in after]


def test_wrong_key_is_explained_and_nothing_is_stored(client):
    r = client.post("/api/v1/integrations/opnsense", json={"url": "https://router.test", "key": "x", "secret": "y"})
    assert r.status_code == 400 and "didn't accept the key" in r.json()["detail"]
    assert client.get("/api/v1/integrations/opnsense").json()["connected"] is False


def test_disconnect_forgets_the_key(client):
    client.post("/api/v1/integrations/opnsense", json={"url": "https://router.test", "key": KEY, "secret": SECRET})
    assert client.delete("/api/v1/integrations/opnsense").json() == {"connected": False}
    with client.sessions() as s:
        assert s.scalars(select(Integration)).first() is None


def _self_signed(tmp_path, name: str, expired: bool = False):
    from cryptography import x509
    from cryptography.hazmat.primitives import hashes, serialization
    from cryptography.hazmat.primitives.asymmetric import ec
    from cryptography.x509.oid import NameOID

    k = ec.generate_private_key(ec.SECP256R1())
    subject = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, name)])
    t = dt.datetime.now(dt.UTC) - (dt.timedelta(days=400) if expired else dt.timedelta(0))
    cert = (x509.CertificateBuilder().subject_name(subject).issuer_name(subject).public_key(k.public_key())
            .serial_number(x509.random_serial_number()).not_valid_before(t - dt.timedelta(minutes=1))
            .not_valid_after(t + dt.timedelta(days=365))
            .add_extension(x509.BasicConstraints(ca=False, path_length=None), critical=True)  # a plain leaf
            .sign(k, hashes.SHA256()))
    pem = cert.public_bytes(serialization.Encoding.PEM).decode()
    (tmp_path / f"{name}.crt").write_text(pem)
    (tmp_path / f"{name}.key").write_bytes(k.private_bytes(serialization.Encoding.PEM,
                                                            serialization.PrivateFormat.PKCS8,
                                                            serialization.NoEncryption()))
    return pem


def _handshake(tmp_path, server_name: str, pinned_pem: str) -> bool:
    """Run a one-shot TLS server on loopback with `server_name`'s certificate; connect trusting `pinned_pem`."""
    import socket
    import ssl
    import threading

    srv_ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    srv_ctx.load_cert_chain(tmp_path / f"{server_name}.crt", tmp_path / f"{server_name}.key")
    listener = socket.create_server(("127.0.0.1", 0))
    port = listener.getsockname()[1]

    def serve() -> None:
        conn, _ = listener.accept()
        try:
            srv_ctx.wrap_socket(conn, server_side=True).close()
        except (ssl.SSLError, OSError):
            conn.close()

    t = threading.Thread(target=serve, daemon=True)
    t.start()
    try:
        with socket.create_connection(("127.0.0.1", port), timeout=5) as raw:
            with opnsense.pinned_context(pinned_pem).wrap_socket(raw):
                return True
    except ssl.SSLCertVerificationError:
        return False
    finally:
        t.join(5)
        listener.close()


def test_pinned_certificate_is_the_only_one_trusted(tmp_path):
    router = _self_signed(tmp_path, "router")
    _self_signed(tmp_path, "impostor")
    fp = opnsense.fingerprint(router)
    assert len(fp) == 95 and fp.count(":") == 31
    assert _handshake(tmp_path, "router", router) is True  # the self-signed router certificate is accepted
    assert _handshake(tmp_path, "impostor", router) is False  # any other certificate is refused


def test_expired_pinned_certificate_is_still_trusted_but_others_are_not(tmp_path):
    router = _self_signed(tmp_path, "router", expired=True)  # like OPNsense's default after ~13 months
    _self_signed(tmp_path, "impostor", expired=True)
    assert opnsense.certificate_expiry(router) < dt.datetime.now(dt.UTC)
    assert _handshake(tmp_path, "router", router) is True
    assert _handshake(tmp_path, "impostor", router) is False


def test_check_again_uses_the_stored_key(client):
    client.post("/api/v1/integrations/opnsense", json={"url": "https://router.test", "key": KEY, "secret": SECRET})
    r = client.post("/api/v1/integrations/opnsense/check")
    assert r.status_code == 200 and r.json()["capabilities"]["arp"]["status"] == "ok"
    assert r.json()["capabilities"]["arp"]["path"] == "/api/diagnostics/interface/get_arp"


ROUTER = {
    "/api/interfaces/overview/interfaces_info": {"rows": [
        {"identifier": "wan", "description": "WAN", "device": "igc0", "addr4": "100.64.12.34/21", "status": "up",
         "media": "1000baseT <full-duplex>"},
        {"identifier": "lan", "description": "LAN", "device": "igc1", "addr4": "10.20.0.1/24", "status": "up",
         "media": "100baseTX <full-duplex>"},
        {"identifier": "opt2", "description": "IOT", "device": "vlan030", "addr4": "10.30.0.1/24", "vlan_tag": "30"},
        {"identifier": "", "description": "Loopback", "device": "lo0", "addr4": "127.0.0.1/8"}]},
    "/api/routes/gateway/status": {"items": [{"name": "WAN_GW", "address": "100.64.12.1", "delay": "4.2 ms",
                                              "status_translated": "Online"}]},
    "/api/dnsmasq/leases/search": {"rows": [{"hwaddr": "24:0a:c4:00:00:05", "hostname": "plug-kitchen"}]},
    "/api/diagnostics/system/system_information": {"name": "router", "versions": ["OPNsense 25.1.2-amd64", "FreeBSD"]},
    "/api/diagnostics/cpu_usage/get_c_p_u_type": ["Example CPU (4 cores, 4 threads)"],
    "/api/diagnostics/system/system_resources": {"memory": {"total": str(8 * 2**30)}},
    "/api/diagnostics/system/system_time": {"uptime": "3 days, 01:02:03"},
    "/api/diagnostics/interface/get_arp": [
        {"mac": "0c:11:22:00:00:10", "ip": "10.20.0.10", "intf": "igc1", "manufacturer": "Example"},  # also swept
        {"mac": "0c:11:22:00:0f:01", "ip": "10.30.0.1", "intf": "vlan030", "permanent": True},  # the router itself
        {"mac": "24:0a:c4:00:00:05", "ip": "10.30.0.5", "intf": "vlan030", "manufacturer": "Espressif Inc."},
        {"mac": "c0:56:e3:00:00:06", "ip": "10.30.0.6", "intf": "vlan030", "manufacturer": "Hangzhou Hikvision"},
        {"mac": "c0:56:e3:00:00:07", "ip": "10.30.0.7", "intf": "vlan030", "expired": True},
        {"mac": "aa:bb:cc:00:00:01", "ip": "100.64.12.1", "intf": "igc0"}],  # WAN side: not a home device
}


def fake_router(request: httpx.Request) -> httpx.Response:
    if request.headers.get("authorization") != "Basic " + base64.b64encode(f"{KEY}:{SECRET}".encode()).decode():
        return httpx.Response(401)
    body = ROUTER.get(request.url.path)
    return httpx.Response(200, json=body) if body is not None else httpx.Response(404)


def test_router_sync_adds_vlans_devices_and_the_internet_link(tmp_path):
    from scavenger.discovery.scan import Scanner
    from scavenger.integrations import router_sync
    from scavenger.model.graph import build_graph
    from scavenger.model.insights import insights, summarise
    from scavenger.model.store import Coverage
    from tests.test_discovery import SEG

    net = FakeNet()
    sc = make_scanner(net)
    vault = Vault(tmp_path / "master.key")
    transport = httpx.MockTransport(fake_router)
    client = opnsense.Client("https://router.test", KEY, SECRET, transport=transport)
    caps = client.check().capabilities
    with sc.engine.sessions.begin() as s:
        s.add(Integration(kind="opnsense", url="https://router.test", capabilities=caps,
                          secret=vault.encrypt({"key": KEY, "secret": SECRET}, "opnsense")))
    checked = []

    async def tcp(ips, ports):  # noqa: ANN001, ANN202
        checked.extend(ips)
        return await net.tcp(ips, ports)

    from dataclasses import replace
    scanner = Scanner(replace(sc.config, probe_routed=True), sc.engine, segments=lambda: [SEG], arp=net.arp, tcp=tcp,
                      mdns=net.mdns,
                      rdns=net.rdns, web=net.web,
                      router=lambda run, local: router_sync.sync(sc.engine, vault, run, local, transport))
    default = Scanner(sc.config, sc.engine, segments=lambda: [SEG], arp=net.arp, tcp=tcp, mdns=net.mdns,
                      rdns=net.rdns, web=net.web,
                      router=lambda run, local: router_sync.sync(sc.engine, vault, run, local, transport))
    asyncio.run(default.run_once())
    assert not [ip for ip in checked if ip.startswith("10.30.")]  # by default: no probing across the router
    checked.clear()
    asyncio.run(scanner.run_once())
    assert scanner.status.router_networks == ["LAN", "IOT"]
    assert "10.30.0.5" in checked and "10.30.0.7" not in checked  # other networks get a port check too
    with sc.engine.sessions.begin() as s:
        g = build_graph(s)
        by_name = {n["name"]: n for n in g["nodes"]}
        assert len([n for n in g["nodes"] if n["name"] == "pve1"]) == 1  # same MAC: one device, not two
        assert not [n for n in g["nodes"] if n["name"] == "10.30.0.1"]  # the router's own address: not a device
        assert by_name["plug-kitchen"]["category"] == "iot_other"  # DHCP name + Espressif maker
        cam = next(n for n in g["nodes"] if "router:vlan030:10.30.0.0/24" in n["networks"]
                   and n["name"] != "plug-kitchen")
        assert cam["category"] == "camera" and "maker" in cam["category_reason"]
        summary = summarise(s, g)
        names = {d["subnet"]: (d["name"], d["vlan"], d["local"]) for d in summary["network_details"]}
        assert names == {"10.20.0.0/24": ("LAN", None, True), "10.30.0.0/24": ("IOT", 30, False)}
        assert summary["wan"] == {"address": "100.64.12.34", "link": "up", "cgnat": True, "private": False,
                                  "gateway": "100.64.12.1", "online": True, "latency_ms": 4.2,
                                  "interface": "igc0", "speed_mbit": 1000}
        lan = next(d for d in summary["network_details"] if d["name"] == "LAN")
        assert (lan["nic"], lan["speed_mbit"]) == ("igc1", 100)
        rules = [i["rule"] for i in insights(s, g, limit=10)]
        assert "cgnat" in rules and "one-network" not in rules
        assert s.get(Integration, "opnsense").state["best_mbit"]["igc1"] == 100
        assert "slow-link" in rules  # the LAN link negotiated 100 Mbit/s
        from scavenger.model.store import Integration as I
        assert s.get(I, "opnsense").state["system"] == {"product": "OPNsense", "version": "25.1.2",
                                                      "cpu": "Example CPU (4 cores, 4 threads)", "memory_gb": 8.0,
                                                      "uptime": "3 days, 01:02:03"}
        assert "new-devices" not in rules  # a newly connected network's devices aren't "new"
        methods = {(c.scope, c.method) for c in s.scalars(select(Coverage)).all()}
        assert ("router:vlan030:10.30.0.0/24", "opnsense-arp") in methods
        assert ("router:vlan030:10.30.0.0/24", "tcp-connect") in methods


def test_a_quiet_device_behind_the_router_is_never_called_gone(tmp_path, monkeypatch):
    """Routers drop quiet devices from their ARP table after ~20 minutes: silence there proves nothing."""
    from scavenger.integrations import router_sync
    from scavenger.model.graph import build_graph
    from tests.test_discovery import SEG
    net = FakeNet()
    sc = make_scanner(net)
    vault = Vault(tmp_path / "master.key")
    transport = httpx.MockTransport(fake_router)
    caps = opnsense.Client("https://router.test", KEY, SECRET, transport=transport).check().capabilities
    with sc.engine.sessions.begin() as s:
        s.add(Integration(kind="opnsense", url="https://router.test", capabilities=caps,
                          secret=vault.encrypt({"key": KEY, "secret": SECRET}, "opnsense")))
    from scavenger.discovery.scan import Scanner
    scanner = Scanner(sc.config, sc.engine, segments=lambda: [SEG], arp=net.arp, tcp=net.tcp, mdns=net.mdns,
                      rdns=net.rdns, web=net.web,
                      router=lambda run, local: router_sync.sync(sc.engine, vault, run, local, transport))
    asyncio.run(scanner.run_once())
    arp_path = "/api/diagnostics/interface/get_arp"
    monkeypatch.setitem(ROUTER, arp_path, [a for a in ROUTER[arp_path] if a["intf"] != "vlan030"])
    for _ in range(6):
        asyncio.run(scanner.run_once())
    with sc.engine.sessions.begin() as s:
        plug = next(n for n in build_graph(s)["nodes"] if n["name"] == "plug-kitchen")
        assert plug["presence"] == "present"  # quiet, not gone
        later = next(n for n in build_graph(s, dt.datetime.now(dt.UTC) + dt.timedelta(days=2))["nodes"]
                     if n["name"] == "plug-kitchen")
        assert later["presence"] == "stale"  # after a day of silence: "not seen lately"


def test_old_duplicates_of_the_router_are_folded_into_it(tmp_path):
    from scavenger.integrations import router_sync
    from scavenger.model.graph import build_graph
    from scavenger.model.observations import Identifier, IdType, Kind, Observation, Scope
    from tests.test_discovery import SEG
    net = FakeNet()
    sc = make_scanner(net)
    asyncio.run(sc.run_once())
    scope = "router:vlan030:10.30.0.0/24"
    sc.engine.ingest([Observation(collector="opnsense", run="old", scope=Scope(kind="segment", id=scope),
                                  subject=[Identifier(type=IdType.MAC, value="0c:11:22:00:0f:01"),
                                           Identifier(type=IdType.IPV4, value="10.30.0.1", scope=scope)],
                                  kind=Kind.HOST_SEEN)])  # how an earlier version recorded the router on IOT
    vault = Vault(tmp_path / "master.key")
    transport = httpx.MockTransport(fake_router)
    caps = opnsense.Client("https://router.test", KEY, SECRET, transport=transport).check().capabilities
    with sc.engine.sessions.begin() as s:
        assert [n for n in build_graph(s)["nodes"] if n["name"] == "10.30.0.1"]
        s.add(Integration(kind="opnsense", url="https://router.test", capabilities=caps,
                          secret=vault.encrypt({"key": KEY, "secret": SECRET}, "opnsense")))
    sc.engine.start_run("r2")
    router_sync.sync(sc.engine, vault, "r2", {str(SEG.network): SEG.scope_id}, transport)
    with sc.engine.sessions.begin() as s:
        nodes = build_graph(s)["nodes"]
        assert not [n for n in nodes if n["name"] == "10.30.0.1"]
        assert len([n for n in nodes if n["gateway"]]) == 1


def test_slow_router_links_say_which_cable_and_whether_it_got_worse():
    from scavenger.model.insights import _slow_links

    def net(name, nic, mbit, vlan=None, link="up"):
        return {"name": name, "interface": nic, "speed_mbit": mbit, "vlan": vlan, "link": link}
    assert _slow_links({}) == [] and _slow_links({"networks": [net("LAN", "igc1", 1000)]}) == []
    assert _slow_links({"networks": [net("LAN", "igc1", 100, link="down")]}) == []
    one = _slow_links({"networks": [net("LAN", "igc1", 100), net("IOT", "vlan01", 100, 30)]})[0]
    assert one.title == "Your router's link to LAN runs at 100 Mbit/s" and "port igc1" in one.explanation
    two = _slow_links({"networks": [net("LAN", "igc1", 100), net("LAB", "igc3", 1000)],
                       "best_mbit": {"igc1": 100, "igc3": 2500}})[0]
    assert two.title == "Your router's links to LAN and LAB are slow" and two.dismiss != one.dismiss
    assert "LAN: 100 Mbit/s. LAB: 1 Gbit/s (was 2.5 Gbit/s)." in two.explanation
    assert len(_slow_links({"networks": [net("IOT", "vlan01", 100, 30)]})) == 1
