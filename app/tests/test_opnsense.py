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
    assert opnsense.normalise_url("192.168.0.1:8443/") == "https://192.168.0.1:8443"
    for bad in ("https://192.168.0.1/ui/login", "ftp://x", "https://169.254.169.254"):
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
    r = client.post("/api/v1/integrations/opnsense", json={"url": "http://router.test", "key": KEY, "secret": SECRET})
    assert r.status_code == 200, r.text
    st = r.json()
    assert st["connected"] and st["url"] == "http://router.test"
    caps = {k: v["status"] for k, v in st["capabilities"].items()}
    assert caps == {"arp": "ok", "interfaces": "ok", "gateways": "forbidden", "leases": "ok"}
    assert st["capabilities"]["gateways"]["privilege"] == "Status: Gateways"  # tells the user what to add
    assert SECRET not in r.text and SECRET not in client.get("/api/v1/integrations/opnsense").text
    with client.sessions() as s:
        row = s.scalars(select(Integration)).one()
        assert SECRET not in row.secret and KEY not in row.secret
        assert Vault(client.tmp / "keys" / "master.key").decrypt(row.secret, "opnsense")["secret"] == SECRET
    after = client.get("/api/v1/home").json()["next_steps"]
    assert "connect-router" not in [s["id"] for s in after]


def test_wrong_key_is_explained_and_nothing_is_stored(client):
    r = client.post("/api/v1/integrations/opnsense", json={"url": "http://router.test", "key": "x", "secret": "y"})
    assert r.status_code == 400 and "didn't accept the key" in r.json()["detail"]
    assert client.get("/api/v1/integrations/opnsense").json()["connected"] is False


def test_disconnect_forgets_the_key(client):
    client.post("/api/v1/integrations/opnsense", json={"url": "http://router.test", "key": KEY, "secret": SECRET})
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
    client.post("/api/v1/integrations/opnsense", json={"url": "http://router.test", "key": KEY, "secret": SECRET})
    r = client.post("/api/v1/integrations/opnsense/check")
    assert r.status_code == 200 and r.json()["capabilities"]["arp"]["status"] == "ok"
    assert r.json()["capabilities"]["arp"]["path"] == "/api/diagnostics/interface/get_arp"
