"""Entry point: `python -m scavenger`. Starts the API and the scan schedule in one process."""

from __future__ import annotations

import asyncio
import logging
from contextlib import asynccontextmanager

import uvicorn

from .api import create_app, load_or_create_setup_code
from .config import from_env
from .discovery.scan import Scanner
from .model.engine import Engine
from .model.store import open_store


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    log = logging.getLogger("scavenger")
    cfg = from_env()
    cfg.data_dir.mkdir(parents=True, exist_ok=True)
    engine = Engine(open_store(cfg.db_url))
    scanner = Scanner(cfg, engine)
    code = load_or_create_setup_code(cfg.data_dir)
    log.info("Scavenger is starting on port %d.", cfg.port)
    log.info("Setup code: %s  (needed to use Scavenger until you create your account)", code)

    app = create_app(scanner, code)

    @asynccontextmanager
    async def lifespan(_app):  # noqa: ANN001, ANN202
        task = asyncio.create_task(scanner.schedule())
        yield
        task.cancel()

    app.router.lifespan_context = lifespan
    uvicorn.run(app, host="0.0.0.0", port=cfg.port, log_level="warning", proxy_headers=False)  # noqa: S104


if __name__ == "__main__":
    main()
