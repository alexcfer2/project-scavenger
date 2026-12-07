"""Encryption of stored credentials (THREAT-MODEL.md §4.3).

AES-256-GCM with a random nonce per value. The master key lives in its own file, not in the database, so a
copy of the database alone reveals nothing. It can also be supplied as a Docker secret
(SCAVENGER_MASTER_KEY_FILE). Honest limit: this does not protect credentials from a compromised running app;
read-only, least-privilege credentials do.
"""

from __future__ import annotations

import base64
import json
import os
from pathlib import Path

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers.aead import AESGCM

VERSION = b"v1"


class Vault:
    def __init__(self, key_file: Path):
        self.key_file = key_file
        self._key: bytes | None = None

    def _load(self) -> bytes:
        if self._key is None:
            if not self.key_file.exists():
                self.key_file.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
                fd = os.open(self.key_file, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
                with os.fdopen(fd, "wb") as f:
                    f.write(base64.b64encode(AESGCM.generate_key(bit_length=256)))
            self._key = base64.b64decode(self.key_file.read_bytes().strip())
            if len(self._key) != 32:
                raise ValueError("master key file is not a 256-bit key")
        return self._key

    def encrypt(self, value: dict, context: str) -> str:
        nonce = os.urandom(12)
        ct = AESGCM(self._load()).encrypt(nonce, json.dumps(value).encode(), context.encode())
        return (VERSION + b"." + base64.b64encode(nonce + ct)).decode()

    def master_key(self) -> bytes:
        return self._load()

    def decrypt(self, blob: str, context: str) -> dict:
        return self.open_with(self._load(), blob, context)

    @staticmethod
    def open_with(key: bytes, blob: str, context: str) -> dict:
        """Raises ValueError, and only that, when it can't be read."""
        version, _, data = blob.encode().partition(b".")
        if version != VERSION:
            raise ValueError("unknown secret format")
        raw = base64.b64decode(data)
        try:
            return json.loads(AESGCM(key).decrypt(raw[:12], raw[12:], context.encode()))
        except InvalidTag:
            raise ValueError("this credential was saved with a different key") from None
