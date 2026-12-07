"""Entry point: `python -m scavenger`. Starts the API and the scan schedule in one process."""

from __future__ import annotations

import asyncio
import logging
import os
from contextlib import asynccontextmanager
from pathlib import Path

import uvicorn

from . import __version__
from .api import create_app
from .auth import Accounts, SetupCode
from .config import from_env
from .discovery.scan import Scanner
from .integrations import cloudflare, docker, hypervisor_sync, nas, router_sync, tailscale, wireguard
from .model.engine import Engine
from .model.store import open_store
from .monitor import Monitor
from .updates import Updates
from .vault import Vault


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    logging.getLogger("httpx").setLevel(logging.WARNING)  # it logs every address it fetches
    log = logging.getLogger("scavenger")
    cfg = from_env()
    cfg.data_dir.mkdir(parents=True, exist_ok=True)
    engine = Engine(open_store(cfg.db_url))
    key_file = os.environ.get("SCAVENGER_MASTER_KEY_FILE") or str(cfg.data_dir / "keys" / "master.key")
    vault = Vault(Path(key_file))
    scanner = Scanner(cfg, engine, router=lambda run, local: router_sync.sync(engine, vault, run, local),
                      hypervisor=lambda run: hypervisor_sync.sync(engine, vault, run),
                      remotes=(lambda: tailscale.sync(engine, vault), lambda: cloudflare.sync(engine, vault),
                               lambda: docker.sync(engine), lambda: nas.sync(engine, vault),
                               lambda: wireguard.sync(engine, vault)))
    setup = SetupCode(cfg.data_dir)
    log.info("Scavenger %s is starting. Open http://<this machine>:%d in your browser.", __version__, cfg.port)
    if not Accounts(engine.sessions).has_users():
        log.info("Setup code: %s  (you'll be asked for it once, to create your account)", setup.get_or_create())
    else:
        setup.consume()

    updates = Updates(engine.sessions)
    monitor = Monitor(engine)
    app = create_app(scanner, setup, vault=vault, updates=updates, monitor=monitor)

    @asynccontextmanager
    async def lifespan(_app):  # noqa: ANN001, ANN202
        tasks = [asyncio.create_task(scanner.schedule()), asyncio.create_task(updates.schedule()),
                 asyncio.create_task(monitor.schedule()), asyncio.create_task(monitor.nightly())]
        yield
        for task in tasks:
            task.cancel()

    app.router.lifespan_context = lifespan
    uvicorn.run(app, host="0.0.0.0", port=cfg.port, log_level="warning", proxy_headers=False)  # noqa: S104


if __name__ == "__main__":
    main()
