import os
import queue
import signal
import subprocess
import sys
import threading
import time
from datetime import UTC, datetime, timedelta
from pathlib import Path

from typer.testing import CliRunner

from domeoftherock.cli import app
from domeoftherock.plugin import SystemClock

EXE = Path(sys.executable).parent / "domeoftherock"


class Lines:
    """Collects a stream's lines on a thread, so waiting for one can time out."""

    def __init__(self, stream):
        self._lines = queue.Queue()
        self.seen = []
        threading.Thread(target=self._read, args=(stream,), daemon=True).start()

    def _read(self, stream):
        for line in stream:
            self._lines.put(line)
        self._lines.put(None)

    def wait_for(self, text, timeout=10):
        deadline = time.monotonic() + timeout
        while (remaining := deadline - time.monotonic()) > 0:
            try:
                line = self._lines.get(timeout=remaining)
            except queue.Empty:
                break
            if line is None:
                break
            self.seen.append(line)
            if text in line:
                return
        raise AssertionError(f"{text!r} not seen in:\n{''.join(self.seen)}")


def test_daemon_loads_plugins_and_stops_on_sigterm(tmp_path):
    env = os.environ | {"XDG_CONFIG_HOME": str(tmp_path / "config")}
    root = tmp_path / "root"
    daemon = subprocess.Popen(
        [EXE, "--root", root, "daemon"],
        stderr=subprocess.PIPE,
        text=True,
        env=env,
    )
    try:
        log = Lines(daemon.stderr)
        log.wait_for("plugins: location, sun, timezone, weather")
        log.wait_for("std/sun did not resolve")  # the last link checked
        assert (root / "run").is_dir()
        for name in ("location", "timezone", "weather", "sun"):
            assert (root / "std" / name).is_symlink()
        daemon.send_signal(signal.SIGTERM)
        log.wait_for("stopped")
        assert daemon.wait(timeout=10) == 0
    finally:
        if daemon.poll() is None:
            daemon.kill()
            daemon.wait()


def test_daemon_reports_a_bad_config(tmp_path):
    (tmp_path / "domeoftherock").mkdir()
    (tmp_path / "domeoftherock/config.toml").write_text("[weather\n")
    result = CliRunner().invoke(
        app,
        ["--root", str(tmp_path / "root"), "daemon"],
        env={"XDG_CONFIG_HOME": str(tmp_path)},
    )
    assert result.exit_code == 1
    assert "config.toml" in result.output


async def test_system_clock_sleeps_until_a_wall_time():
    clock = SystemClock()
    await clock.sleep_until(clock.now() - timedelta(hours=1))  # past: no wait
    target = datetime.now(UTC) + timedelta(seconds=0.2)
    await clock.sleep_until(target)
    assert datetime.now(UTC) >= target
