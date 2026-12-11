"""Plugin discovery, inboxes and supervision (design 1.5)."""

import asyncio
import logging
from collections.abc import Iterable
from datetime import timedelta
from importlib.metadata import entry_points
from typing import Any

import httpx

from domeoftherock.config import Config, enabled, section
from domeoftherock.events import Bus, Event, EventType
from domeoftherock.plugin import Clock, Command, Context, Plugin
from domeoftherock.tree import Tree

log = logging.getLogger(__name__)

GROUP = "domeoftherock.plugins"
MIN_BACKOFF = 1.0
MAX_BACKOFF = 300.0


def discover(config: Config) -> list[Plugin]:
    """Load the enabled plugins from the entry-point group, sorted by name.

    A plugin that fails to load is logged and skipped; the others still run.
    """
    plugins = []
    for entry in sorted(entry_points(group=GROUP), key=lambda e: e.name):
        if not enabled(config, entry.name):
            log.info("plugin %s is disabled", entry.name)
            continue
        try:
            plugin = entry.load()()
        except Exception:
            log.exception("cannot load plugin %s", entry.name)
            continue
        if plugin.name != entry.name:
            log.error("plugin %s calls itself %s; skipped", entry.name, plugin.name)
            continue
        plugins.append(plugin)
    return plugins


class Host:
    """Runs each plugin with its own inbox, and restarts it when it crashes."""

    def __init__(
        self,
        plugins: Iterable[Plugin],
        *,
        tree: Tree,
        bus: Bus,
        clock: Clock,
        http: httpx.AsyncClient,
        config: Config,
    ) -> None:
        self.tree = tree
        self.bus = bus
        self.clock = clock
        self.http = http
        self.config = config
        self._runners = {plugin.name: _Runner(plugin, self) for plugin in plugins}

    @property
    def names(self) -> list[str]:
        return list(self._runners)

    def send(self, to: str, command: Command) -> None:
        """Queue `command` in a plugin's inbox, or fail it at once if that can't be."""
        runner = self._runners.get(to)
        if runner is None:
            command.reply(ok=False, errors=[f"no plugin named {to!r} is running"])
        else:
            runner.send(command)

    async def run(self) -> None:
        """Run every plugin until cancelled."""
        async with asyncio.TaskGroup() as tasks:
            for runner in self._runners.values():
                tasks.create_task(runner.supervise(), name=f"plugin {runner.name}")
            await asyncio.get_running_loop().create_future()


class _Runner:
    def __init__(self, plugin: Plugin, host: Host) -> None:
        self.plugin = plugin
        self.name = plugin.name
        self._host = host
        self._ctx: Context | None = None  # None while waiting to restart

    def send(self, command: Command) -> None:
        if self._ctx is None:
            command.reply(ok=False, errors=[f"{self.name} is restarting after a crash"])
        else:
            self._ctx.post(command)

    async def supervise(self) -> None:
        host = self._host
        backoff = MIN_BACKOFF
        while True:
            # A fresh inbox on every start: events from while the plugin was down are
            # not replayed, since it rebuilds its files from disk when it starts.
            queue: asyncio.Queue[Any] = asyncio.Queue()
            ctx = Context(
                self.name,
                queue=queue,
                tree=host.tree,
                bus=host.bus,
                clock=host.clock,
                http=host.http,
                config=section(host.config, self.name),
            )
            host.bus.subscribe(queue)
            self._ctx = ctx
            started = host.clock.now()
            try:
                await self.plugin.run(ctx)
                error = "run() returned"
                log.error("plugin %s stopped: %s", self.name, error)
            except asyncio.CancelledError:
                ctx.fail_commands(f"{self.name}: the daemon is stopping")
                raise
            except Exception as e:
                error = f"{type(e).__name__}: {e}"
                log.exception("plugin %s crashed", self.name)
            finally:
                host.bus.unsubscribe(queue)
                self._ctx = None

            ctx.fail_commands(f"{self.name} crashed: {error}")
            host.bus.emit(
                Event("core", EventType.ERROR, f"data/{self.name}", message=error)
            )
            if (host.clock.now() - started).total_seconds() >= MAX_BACKOFF:
                backoff = MIN_BACKOFF
            log.info("restarting %s in %gs", self.name, backoff)
            await host.clock.sleep_until(host.clock.now() + timedelta(seconds=backoff))
            backoff = min(backoff * 2, MAX_BACKOFF)
