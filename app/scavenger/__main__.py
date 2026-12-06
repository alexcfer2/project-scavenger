"""Entry point: `python -m scavenger`. Starts the API and the scan schedule in one process."""

from __future__ import annotations

import asyncio
import logging
import os
from contextlib import asynccontextmanager
from pathlib import Path

import uvicorn

from .api import create_app
from .auth import Accounts, SetupCode
from .config import from_env
from .discovery.scan import Scanner
from .model.engine import Engine
from .model.store import open_store
from .vault import Vault


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    log = logging.getLogger("scavenger")
    cfg = from_env()
    cfg.data_dir.mkdir(parents=True, exist_ok=True)
    engine = Engine(open_store(cfg.db_url))
    scanner = Scanner(cfg, engine)
    setup = SetupCode(cfg.data_dir)
    log.info("Scavenger is starting. Open http://<this machine>:%d in your browser.", cfg.port)
    if not Accounts(engine.sessions).has_users():
        log.info("Setup code: %s  (you'll be asked for it once, to create your account)", setup.get_or_create())
    else:
        setup.consume()

    key_file = os.environ.get("SCAVENGER_MASTER_KEY_FILE") or str(cfg.data_dir / "keys" / "master.key")
    app = create_app(scanner, setup, vault=Vault(Path(key_file)))

    @asynccontextmanager
    async def lifespan(_app):  # noqa: ANN001, ANN202
        task = asyncio.create_task(scanner.schedule())
        yield
        task.cancel()

    app.router.lifespan_context = lifespan
    uvicorn.run(app, host="0.0.0.0", port=cfg.port, log_level="warning", proxy_headers=False)  # noqa: S104


if __name__ == "__main__":
    main()
