# =============================================================================
# Copyright (c) 2026 ZombieTech LLC. All rights reserved.
#
# SPDX-License-Identifier: PolyForm-Strict-1.0.0
# See LICENSE in the project root for the full terms.
#
# Licensing inquiries: license@zombietech.biz
# =============================================================================

from __future__ import annotations

import os
import socket
import subprocess
import sys
import time
from pathlib import Path

from zt_devkit import devrun

# ai: claude-opus-5-5 | 2026-11-12


def test_read_env_file_parses_keys_and_skips_comments(tmp_path: Path) -> None:
    env = tmp_path / ".env"
    env.write_text("# comment\n\nA=1\n  B = two words  \nC=x=y\nnot a pair\n", encoding="utf-8")

    assert devrun.read_env_file(env) == {"A": "1", "B": "two words", "C": "x=y"}


def test_read_env_file_missing_returns_empty(tmp_path: Path) -> None:
    assert devrun.read_env_file(tmp_path / "nope.env") == {}


def test_free_port_is_bindable() -> None:
    port = devrun.free_port()
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind(("0.0.0.0", port))


def test_wait_for_port_sees_a_listener() -> None:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as server:
        server.bind(("127.0.0.1", 0))
        server.listen()
        assert devrun.wait_for_port(server.getsockname()[1], timeout=2) is True


def test_wait_for_port_returns_early_when_the_process_exits() -> None:
    proc = subprocess.Popen([sys.executable, "-c", "pass"])
    proc.wait()
    started = time.monotonic()

    assert devrun.wait_for_port(devrun.free_port(), proc=proc, timeout=30) is False
    assert time.monotonic() - started < 5


def test_kill_process_tree_kills_child_and_grandchild() -> None:
    grandchild_code = "import time; time.sleep(60)"
    child_code = (
        "import subprocess, sys, time; "
        f"p = subprocess.Popen([sys.executable, '-c', {grandchild_code!r}]); "
        "print(p.pid, flush=True); time.sleep(60)"
    )
    proc = subprocess.Popen([sys.executable, "-c", child_code], stdout=subprocess.PIPE, text=True)
    assert proc.stdout is not None
    grandchild_pid = int(proc.stdout.readline())

    devrun.kill_process_tree(proc)

    assert proc.wait(timeout=10) is not None
    assert not _pid_alive(grandchild_pid)


def test_kill_process_tree_ignores_none_and_exited() -> None:
    devrun.kill_process_tree(None)
    proc = subprocess.Popen([sys.executable, "-c", "pass"])
    proc.wait()
    devrun.kill_process_tree(proc)


def test_npm_install_needed(tmp_path: Path) -> None:
    (tmp_path / "package.json").write_text("{}", encoding="utf-8")
    assert devrun.npm_install_needed(tmp_path) is True

    modules = tmp_path / "node_modules"
    modules.mkdir()
    os.utime(tmp_path / "package.json", (1_000, 1_000))
    assert devrun.npm_install_needed(tmp_path) is False

    os.utime(tmp_path / "package.json", (modules.stat().st_mtime + 10,) * 2)
    assert devrun.npm_install_needed(tmp_path) is True


def _pid_alive(pid: int) -> bool:
    deadline = time.monotonic() + 5
    while time.monotonic() < deadline:
        if sys.platform == "win32":
            out = subprocess.run(
                ["tasklist", "/FI", f"PID eq {pid}", "/NH"], capture_output=True, text=True, check=False
            ).stdout
            alive = str(pid) in out
        else:
            try:
                os.kill(pid, 0)
                alive = True
            except OSError:
                alive = False
        if not alive:
            return False
        time.sleep(0.2)
    return True
