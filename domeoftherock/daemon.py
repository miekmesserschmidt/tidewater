"""The daemon: wires the core together and runs until SIGTERM or SIGINT."""

import asyncio
import logging
import signal
from importlib.metadata import version

import httpx

from domeoftherock.config import load
from domeoftherock.events import Bus
from domeoftherock.host import Host, discover
from domeoftherock.paths import Paths, ensure
from domeoftherock.plugin import SystemClock
from domeoftherock.tree import Tree

log = logging.getLogger(__name__)


def run(paths: Paths) -> None:
    """Run the daemon until SIGTERM or SIGINT. Raises ConfigError for a bad config."""
    asyncio.run(_main(paths))


async def _main(paths: Paths) -> None:
    main = asyncio.current_task()
    assert main is not None
    loop = asyncio.get_running_loop()
    for sig in (signal.SIGTERM, signal.SIGINT):
        loop.add_signal_handler(sig, main.cancel)
    try:
        await serve(paths)
    except asyncio.CancelledError:
        log.info("stopped")


async def serve(paths: Paths) -> None:
    config = load(paths.config)
    ensure(paths)
    clock = SystemClock()
    plugins = discover(config)
    log.info("root %s", paths.root)
    log.info("plugins: %s", ", ".join(p.name for p in plugins) or "none")
    headers = {"User-Agent": f"domeoftherock/{version('domeoftherock')}"}
    async with httpx.AsyncClient(timeout=30, headers=headers) as http:
        host = Host(
            plugins,
            tree=Tree(paths.root),
            bus=Bus(clock.now),
            clock=clock,
            http=http,
            config=config,
        )
        await host.run()
