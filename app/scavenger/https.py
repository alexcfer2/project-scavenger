"""HTTPS, always on beside plain HTTP, on its own port.

With your own certificate (SCAVENGER_TLS_CERT and SCAVENGER_TLS_KEY), or one Scavenger makes for itself. A self-made one
encrypts just as well, but browsers can't check who made it, so they warn once on each device.
"""

from __future__ import annotations

import contextlib
import ipaddress
import logging
import os
import socket
from datetime import UTC, datetime, timedelta
from pathlib import Path

import uvicorn
from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.x509.oid import NameOID

log = logging.getLogger("scavenger.https")
DAYS = 820  # the longest some devices accept


def own_names() -> list[x509.GeneralName]:
    names: list[x509.GeneralName] = [x509.DNSName("localhost"), x509.IPAddress(ipaddress.ip_address("127.0.0.1"))]
    with contextlib.suppress(OSError, ValueError):
        names.append(x509.DNSName(socket.gethostname()))
    with contextlib.suppress(Exception):
        from .discovery.scopes import interface_segments
        names += [x509.IPAddress(ipaddress.ip_address(str(s.address))) for s in interface_segments()]
    return names


def make_certificate(cert: Path, key: Path) -> None:
    private = ec.generate_private_key(ec.SECP256R1())
    who = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "Scavenger")])
    t = datetime.now(UTC)
    made = (x509.CertificateBuilder().subject_name(who).issuer_name(who).public_key(private.public_key())
            .serial_number(x509.random_serial_number()).not_valid_before(t - timedelta(days=1))
            .not_valid_after(t + timedelta(days=DAYS))
            .add_extension(x509.SubjectAlternativeName(own_names()), critical=False)
            .add_extension(x509.BasicConstraints(ca=False, path_length=None), critical=True)
            .sign(private, hashes.SHA256()))
    cert.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    for path, data in ((key, private.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8,
                                                   serialization.NoEncryption())),
                       (cert, made.public_bytes(serialization.Encoding.PEM))):
        path.unlink(missing_ok=True)
        with os.fdopen(os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "wb") as f:
            f.write(data)


def certificate(keys: Path) -> tuple[Path, Path]:
    mine = os.environ.get("SCAVENGER_TLS_CERT"), os.environ.get("SCAVENGER_TLS_KEY")
    if all(mine):
        return Path(mine[0]), Path(mine[1])
    cert, key = keys / "https.crt", keys / "https.key"
    try:
        good = x509.load_pem_x509_certificate(cert.read_bytes()).not_valid_after_utc - datetime.now(UTC) \
            > timedelta(days=30) and key.exists()
    except (OSError, ValueError):
        good = False
    if not good:
        make_certificate(cert, key)
    return cert, key


def fingerprint(keys: Path) -> str | None:
    """Of the certificate Scavenger made itself. Your own renews often and can be checked the normal way."""
    if os.environ.get("SCAVENGER_TLS_CERT"):
        return None
    try:
        return x509.load_pem_x509_certificate((keys / "https.crt").read_bytes()).fingerprint(hashes.SHA256()).hex()
    except (OSError, ValueError):
        return None


class Second(uvicorn.Server):
    """Runs beside the main server, which handles being told to stop."""

    @contextlib.contextmanager
    def capture_signals(self):  # noqa: ANN201
        yield


def prepare(app, keys: Path, port: int) -> tuple[Second, socket.socket] | None:  # noqa: ANN001
    """The HTTPS server and its port, or None: plain HTTP must keep working whatever happens here."""
    try:
        cert, key = certificate(keys)
        server = Second(uvicorn.Config(app, log_level="warning", proxy_headers=False, lifespan="off",
                                       timeout_graceful_shutdown=5,
                                       ssl_certfile=str(cert), ssl_keyfile=str(key)))
        server.config.load()
        sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        sock.bind(("0.0.0.0", port))  # noqa: S104
    except Exception as e:  # noqa: BLE001  a bad certificate file, or the port is taken
        log.warning("HTTPS isn't available: %s", e)
        return None
    return server, sock
