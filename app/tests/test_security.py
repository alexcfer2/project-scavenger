"""Passwords, guessing, oversized requests, the secure address, and backups."""

import asyncio
import sqlite3
import threading

import pytest
from cryptography import x509
from fastapi.testclient import TestClient

from scavenger import backup, https
from scavenger.api import create_app
from scavenger.auth import RateLimiter, SetupCode
from scavenger.config import Config
from scavenger.discovery.scan import Scanner
from scavenger.model.engine import Engine
from scavenger.model.store import Integration, open_store
from scavenger.vault import Vault
from tests.test_api import PASSWORD
from tests.test_discovery import SEG, FakeNet

PHRASE = "correct horse battery"


class Site:
    """A Scavenger with its data on disk."""

    def __init__(self, path, claim=True, base="http://scavenger.test"):
        path.mkdir(exist_ok=True)
        net = FakeNet()
        backup.apply_pending(path)
        engine = Engine(open_store(f"sqlite:///{path / 'scavenger.db'}"))
        self.sessions, self.path, self.restarts = engine.sessions, path, 0
        self.vault, self.setup = Vault(path / "keys" / "master.key"), SetupCode(path)
        sc = Scanner(Config(data_dir=path, mdns_seconds=1), engine, segments=lambda: [SEG], arp=net.arp, tcp=net.tcp,
                     mdns=net.mdns, rdns=net.rdns, web=net.web)
        asyncio.run(sc.run_once())
        self.app = create_app(sc, self.setup, web_dir=path / "noweb", vault=self.vault, https_port=8089,
                              again=self.again)
        self.c = TestClient(self.app, base_url=base)
        if claim:
            self.c.post("/api/v1/setup", json={"code": self.setup.get_or_create(), "name": "A", "username": "a",
                                               "password": PASSWORD})

    def again(self):
        self.restarts += 1

    def backup(self, **kw):
        return self.c.post("/api/v1/backup", json={"password": PASSWORD, "passphrase": PHRASE, **kw})

    def restore(self, blob, headers=None, **kw):
        r = self.c.post("/api/v1/backup/upload", content=blob, headers=headers)
        return r if r.status_code != 200 else self.c.post("/api/v1/backup/restore", json={"passphrase": PHRASE, **kw})


@pytest.fixture
def site(tmp_path):
    return Site(tmp_path / "a")


# ---- signing in

def test_guessing_all_at_once_gets_no_further_than_one_by_one(site):
    site.c.cookies.clear()
    codes = []

    def guess():
        codes.append(site.c.post("/api/v1/login", json={"username": "a", "password": "wrong"}).status_code)
    threads = [threading.Thread(target=guess) for _ in range(20)]
    [t.start() for t in threads]
    [t.join() for t in threads]
    assert codes.count(401) <= 5 and codes.count(429) >= 15


def test_the_limiter_forgets_and_stays_small():
    r = RateLimiter(limit=2, window=60)
    assert [r.attempt("x") for _ in range(3)] == [True, True, False] and r.attempt("y")
    r.reset("x")
    assert r.attempt("x")
    r.MAX_KEYS, r.window = 2, -1
    r.attempt("z")
    assert len(r.tries) <= 2


def test_changing_the_password_signs_everyone_else_out(site):
    other = TestClient(site.app, base_url="http://scavenger.test")
    assert other.post("/api/v1/login", json={"username": "a", "password": PASSWORD}).status_code == 200
    assert site.c.get("/api/v1/security").json()["signed_in"] == 2

    def change(**kw):
        return site.c.post("/api/v1/security/password", json={"current": PASSWORD, "new": "another-long-one", **kw})
    assert change(current="wrong").status_code == 403
    assert change(new="short").status_code == 422
    assert change().json()["signed_in"] == 1
    assert other.get("/api/v1/home").status_code == 401 and site.c.get("/api/v1/home").status_code == 200
    assert other.post("/api/v1/login", json={"username": "a", "password": PASSWORD}).status_code == 401
    assert other.post("/api/v1/login", json={"username": "a", "password": "another-long-one"}).status_code == 200
    site.c.post("/api/v1/security/signout-others")
    assert other.get("/api/v1/home").status_code == 401


# ---- oversized requests

def test_oversized_requests_are_refused_before_login(site):
    site.c.cookies.clear()
    big = b" " * (3 * 1024 * 1024)
    assert site.c.post("/api/v1/login", content=big, headers={"Content-Type": "application/json"}).status_code == 413

    def drip():
        for _ in range(300):
            yield b" " * 10000
    try:  # no length given: cut off part way
        assert site.c.post("/api/v1/login", content=drip()).status_code >= 400
    except Exception as e:  # noqa: BLE001
        assert "Disconnect" in type(e).__name__
    assert site.c.post("/api/v1/login", content=b"{}", headers={"Content-Length": "x"}).status_code >= 400


# ---- the secure address

def test_secure_only_redirects_once_chosen_from_the_secure_side(site):
    assert site.c.post("/api/v1/security/https", json={"only": True}).status_code == 400
    s = TestClient(site.app, base_url="https://scavenger.test")
    r = s.post("/api/v1/login", json={"username": "a", "password": PASSWORD})
    assert "secure" in r.headers["set-cookie"].lower()
    assert s.post("/api/v1/security/https", json={"only": True}).json()["https_only"] is True
    r = site.c.get("/", follow_redirects=False)
    assert r.status_code == 307 and r.headers["location"] == "https://scavenger.test:8089/"
    assert site.c.get("/api/v1/session").status_code == 403 and site.c.get("/healthz").status_code == 200
    site.app.state.secure["port"] = None  # HTTPS isn't running: don't lock everyone out
    assert site.c.get("/api/v1/session").status_code == 200


def test_it_makes_its_own_certificate_and_keeps_it(tmp_path, monkeypatch):
    cert, key = https.certificate(tmp_path / "k")
    first = cert.read_bytes()
    assert key.stat().st_mode & 0o777 == 0o600 and https.certificate(tmp_path / "k")[0].read_bytes() == first
    names = x509.load_pem_x509_certificate(first).extensions.get_extension_for_class(x509.SubjectAlternativeName).value
    assert "localhost" in names.get_values_for_type(x509.DNSName)
    monkeypatch.setattr(https, "DAYS", 5)
    https.make_certificate(cert, key)
    short = cert.read_bytes()
    assert https.certificate(tmp_path / "k")[0].read_bytes() != short  # about to run out: a new one
    monkeypatch.setenv("SCAVENGER_TLS_CERT", "/nope.crt")
    monkeypatch.setenv("SCAVENGER_TLS_KEY", "/nope.key")
    assert https.prepare(None, tmp_path, 0) is None  # yours is broken: plain HTTP still works


# ---- backups

def test_a_backup_moves_everything_to_a_new_installation(site, tmp_path):
    with site.sessions.begin() as s:
        sealed = site.vault.encrypt({"secret": "tok-123"}, "tailscale")
        s.add(Integration(kind="tailscale", url="x", secret=sealed, state={}))
        s.add(Integration(kind="docker:ab", url="", secret="", state={"entity": "x", "port": 1}))
        s.add(Integration(kind="nas:ab", url="", secret="v1.AAAA" + "A" * 60, state={"entity": "x"}))  # unreadable
    devices = len(site.c.get("/api/v1/graph").json()["nodes"])
    site.c.post("/api/v1/design/adopt")
    blob = site.backup().content
    assert blob.startswith(backup.MAGIC)
    for private in (b"tok-123", b"pve1", b"SQLite", site.vault.master_key()):
        assert private not in blob
    assert site.c.get("/api/v1/security").json()["last_backup"]
    assert not [p for p in site.path.iterdir() if p.suffix == ".tmp"]

    new = Site(tmp_path / "b", claim=False)
    code = new.setup.get_or_create()
    assert new.restore(blob, {"X-Setup-Code": "wrong"}).status_code == 403
    assert new.restore(blob).status_code == 403
    r = new.restore(blob, {"X-Setup-Code": code}, code=code)
    assert r.status_code == 200 and r.json()["devices"] >= devices and new.restarts == 1
    new = Site(tmp_path / "b", claim=False)  # started again
    assert new.c.post("/api/v1/login", json={"username": "a", "password": PASSWORD}).status_code == 200
    assert new.c.get("/api/v1/design").json()["exists"]
    with new.sessions() as s:
        assert new.vault.decrypt(s.get(Integration, "tailscale").secret, "tailscale") == {"secret": "tok-123"}
    assert new.vault.master_key() != site.vault.master_key()  # re-encrypted with its own key
    assert (tmp_path / "b" / backup.BEFORE).exists()
    assert site.c.cookies and TestClient(new.app, cookies=dict(site.c.cookies)).get("/api/v1/home").status_code == 401


def test_backing_up_needs_the_password_and_a_real_passphrase(site):
    assert site.backup(password="wrong").status_code == 403
    assert site.backup(passphrase="short").status_code == 422
    site.c.cookies.clear()
    assert site.backup().status_code == 401


def test_restoring_over_an_existing_one_needs_its_owner(site):
    blob = site.backup().content
    assert site.restore(blob, password="wrong").status_code == 403
    assert site.restore(blob, password=PASSWORD, passphrase="not the phrase").status_code == 400
    assert site.restarts == 0 and not (site.path / backup.PENDING).exists()
    assert site.restore(blob, password=PASSWORD).status_code == 200 and site.restarts == 1
    site.c.cookies.clear()
    code = {"X-Setup-Code": "anything"}
    assert site.c.post("/api/v1/backup/upload", content=blob, headers=code).status_code == 401
    assert site.c.post("/api/v1/backup/restore", json={"passphrase": PHRASE, "code": "x"}).status_code == 401


def test_damaged_foreign_or_newer_files_are_refused(site, monkeypatch):
    blob = site.backup().content

    def says(b):
        r = site.restore(b, password=PASSWORD)
        assert r.status_code == 400
        return r.json()["detail"]
    assert "isn't a Scavenger backup" in says(b"hello" * 100)
    assert "damaged" in says(blob[:-5] + b"xxxxx")
    monkeypatch.setattr(backup, "__version__", "99.0.0")
    newer = site.backup().content
    monkeypatch.undo()
    assert "newer Scavenger" in says(newer)
    db = site.path / "x.db"
    con = sqlite3.connect(db)
    con.executescript("CREATE TABLE users(id); CREATE TABLE entities(id); CREATE TABLE integrations(id);"
                      "CREATE TRIGGER t AFTER INSERT ON users BEGIN DELETE FROM entities; END;")
    con.close()
    odd = db.read_bytes()
    real = backup.unlock
    for data, said in ((odd, "doesn't look like"), (b"not a database" * 500, "damaged")):
        monkeypatch.setattr(backup, "unlock", lambda b, p, data=data: (real(blob, p)[0], data))
        assert said in says(blob)
    assert site.restarts == 0 and not (site.path / backup.PENDING).exists()


def test_an_unreadable_credential_is_an_ordinary_error(tmp_path):
    a, b = Vault(tmp_path / "a"), Vault(tmp_path / "b")
    with pytest.raises(ValueError):
        b.decrypt(a.encrypt({"x": 1}, "y"), "y")


def test_keys_are_never_sent_unencrypted():
    from scavenger.integrations import opnsense, proxmox
    with pytest.raises(opnsense.OPNsenseError, match="unencrypted"):
        opnsense.normalise_url("http://router.lan")
    with pytest.raises(proxmox.ProxmoxError, match="unencrypted"):
        proxmox.Client("http://pve.lan:8006", "monitor@pve!readonly", "x")
