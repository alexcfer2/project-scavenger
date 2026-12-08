"""Reading Scavenger: one address, with a key that can only read this."""

from __future__ import annotations

import base64
import binascii
import json
from urllib.parse import urlsplit

import aiohttp


class BadCode(Exception):
    """Not a code from Scavenger."""


class BadKey(Exception):
    """Scavenger doesn't accept the key."""


class Unreachable(Exception):
    """Scavenger didn't answer, or something else did."""


def unpack(code: str) -> dict:
    body = "".join(code.split()).removeprefix("scavenger-")
    try:
        data = json.loads(base64.b64decode(body + "=" * (-len(body) % 4), altchars=b"-_", validate=True))
        url, key, cert = data["url"], data["key"], data.get("cert")
        where = urlsplit(url)
        if where.scheme not in ("http", "https") or not where.hostname or where.path not in ("", "/") or not isinstance(key, str):
            raise ValueError
        if cert is not None and len(bytes.fromhex(cert)) != 32:
            raise ValueError
    except (ValueError, KeyError, TypeError, AttributeError, binascii.Error) as err:
        raise BadCode from err
    return {"url": url.rstrip("/"), "key": key, "cert": cert}


async def read(session: aiohttp.ClientSession, conf: dict) -> dict:
    # Scavenger makes its own certificate. The code said which one to expect, and no other will do.
    ssl = aiohttp.Fingerprint(bytes.fromhex(conf["cert"])) if conf.get("cert") else True
    try:
        async with session.get(f"{conf['url']}/api/v1/alerts", ssl=ssl, allow_redirects=False,
                               headers={"Authorization": f"Bearer {conf['key']}"},
                               timeout=aiohttp.ClientTimeout(total=30)) as r:
            if r.status == 401:
                raise BadKey
            if r.status != 200:
                raise Unreachable(f"Scavenger answered {r.status}")
            data = await r.json()
    except (aiohttp.ClientError, TimeoutError, ValueError) as err:
        raise Unreachable(f"Couldn't read Scavenger: {type(err).__name__}") from err
    if not isinstance(data, dict) or not all(isinstance(data.get(k), list) for k in ("differences", "alerts")):
        raise Unreachable("Something answered, but it isn't Scavenger")
    return data
