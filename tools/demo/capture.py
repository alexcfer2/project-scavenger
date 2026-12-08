"""What Scavenger answers about the made-up home (demo.py), saved for the demo on the website.

    docker run --rm --tmpfs /data:uid=10001 -v "$PWD/tools/demo:/demo:ro" scavenger:latest \
        python /demo/capture.py > web/site/demo/fixtures.json

Run it again whenever the API's answers change shape.
"""

import datetime as dt
import json
import logging
import sys

sys.path.insert(0, "/demo")
logging.disable(logging.CRITICAL)
from demo import build  # noqa: E402

_, send = build()
paths = ["/session", "/home", "/design", "/design/board", "/health", "/security", "/version"]
paths += [f"/integrations/{k}" for k in ("opnsense", "proxmox", "docker", "nas", "tailscale", "cloudflare", "wireguard")]
answers = {p: send("GET", p) for p in paths}
for n in answers["/home"]["graph"]["nodes"]:
    answers[f"/devices/{n['id']}"] = send("GET", f"/devices/{n['id']}")
    for hours in (24, 168):
        answers[f"/health/{n['id']}?hours={hours}"] = send("GET", f"/health/{n['id']}?hours={hours}")
answers["/home"]["scan"] |= {"running": False, "notes": []}
json.dump({"taken": dt.datetime.now(dt.UTC).isoformat(), "answers": answers}, sys.stdout, separators=(",", ":"))
