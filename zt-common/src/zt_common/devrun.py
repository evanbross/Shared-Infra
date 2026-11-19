# =============================================================================
# Copyright (c) 2026 ZombieTech LLC. All rights reserved.
#
# SPDX-License-Identifier: PolyForm-Strict-1.0.0
# See LICENSE in the project root for the full terms.
#
# Licensing inquiries: license@zombietech.biz
# =============================================================================

"""Helpers shared by the apps' dev-runner scripts (main.py / launcher.py / app.py).

Each of these was copied, with small drifts, into several projects. Keep them
dependency-free and side-effect-free at import time.
"""

from __future__ import annotations

import socket
import subprocess
import sys
import time
from pathlib import Path

_IS_WINDOWS = sys.platform == "win32"


# ai: claude-opus-5-5 | 2026-11-12
def read_env_file(path: Path) -> dict[str, str]:
    """Parse a simple KEY=VALUE .env file; {} if it doesn't exist.

    Blank lines and lines starting with # are skipped; keys and values are
    stripped. No quoting or interpolation -- for the few values a dev runner
    needs before the app's own settings loader runs.
    """
    result: dict[str, str] = {}
    if not path.exists():
        return result
    for raw in path.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if line and not line.startswith("#") and "=" in line:
            key, _, value = line.partition("=")
            result[key.strip()] = value.strip()
    return result


# ai: claude-opus-5-5 | 2026-11-12
def free_port() -> int:
    """Ask the OS for an unused TCP port on all interfaces.

    Binds 0.0.0.0 (what the dev servers bind) without SO_REUSEADDR -- on
    Windows that option lets a socket bind a port another process is already
    using, so it would hide exactly the conflict this is meant to avoid.
    There's a short window between releasing the port and the child binding it;
    if another process grabs it first, the child fails to start and
    wait_for_port() reports it.
    """
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind(("0.0.0.0", 0))
        return sock.getsockname()[1]


# ai: claude-opus-5-5 | 2026-11-12
def wait_for_port(
    port: int,
    *,
    proc: subprocess.Popen | None = None,
    timeout: float = 60.0,
    host: str = "127.0.0.1",
) -> bool:
    """True once host:port accepts TCP connections.

    False on timeout, or as soon as proc (the server expected to open the
    port) exits -- so a crashed child is reported immediately instead of
    after the full timeout.
    """
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if proc is not None and proc.poll() is not None:
            return False
        try:
            with socket.create_connection((host, port), timeout=1):
                return True
        except OSError:
            time.sleep(0.5)
    return False


# ai: claude-opus-5-5 | 2026-11-12
def kill_process_tree(proc: subprocess.Popen | None, *, timeout: float = 5.0) -> None:
    """Stop proc and all its children. No-op if proc is None or already exited.

    On Windows, terminate() only kills the immediate process -- e.g. the
    cmd.exe that npm runs under -- and orphans the real server, so this uses
    taskkill /T to take the whole tree. Elsewhere it terminates, then kills
    after timeout seconds.
    """
    if proc is None or proc.poll() is not None:
        return
    if _IS_WINDOWS:
        subprocess.run(
            ["taskkill", "/F", "/T", "/PID", str(proc.pid)],
            capture_output=True,
            check=False,
        )
        return
    proc.terminate()
    try:
        proc.wait(timeout=timeout)
    except subprocess.TimeoutExpired:
        proc.kill()


# ai: claude-opus-5-5 | 2026-11-12
def npm_install_needed(frontend_dir: Path) -> bool:
    """True if node_modules is missing or older than package.json."""
    modules = frontend_dir / "node_modules"
    if not modules.exists():
        return True
    return (frontend_dir / "package.json").stat().st_mtime > modules.stat().st_mtime
