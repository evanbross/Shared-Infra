# =============================================================================
# Copyright (c) 2026 ZombieTech LLC. All rights reserved.
#
# SPDX-License-Identifier: PolyForm-Strict-1.0.0
# See LICENSE in the project root for the full terms.
#
# Licensing inquiries: license@zombietech.biz
# =============================================================================

"""caddy.json sets "enforce_origin": true, so the Caddy admin API rejects any request
without an Origin header matching its own loopback address. These tests use a stub
admin server to prove every call caddy_registry makes sends one."""

from __future__ import annotations

import json
import threading
import time
import urllib.error
import urllib.request
from collections.abc import Callable, Iterator
from http.server import BaseHTTPRequestHandler, HTTPServer

import pytest

from zt_common import caddy_registry

# ai: claude-sonnet-5 | 2026-09-26

class _Recorder(BaseHTTPRequestHandler):
    seen: list[tuple[str, str, str | None]] = []

    def _record(self) -> None:
        length = int(self.headers.get("Content-Length") or 0)
        if length:
            self.rfile.read(length)
        _Recorder.seen.append((self.command, self.path, self.headers.get("Origin")))
        self.send_response(200)
        self.send_header("Content-Length", "2")
        self.end_headers()
        self.wfile.write(b"{}")

    do_GET = do_POST = do_DELETE = do_PUT = do_PATCH = _record

    def log_message(self, *_args: object) -> None:
        pass

@pytest.fixture
def admin_server(monkeypatch: pytest.MonkeyPatch) -> Iterator[tuple[str, list[tuple[str, str, str | None]]]]:
    _Recorder.seen = []
    server = HTTPServer(("127.0.0.1", 0), _Recorder)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    port = server.server_address[1]
    monkeypatch.setattr(caddy_registry, "_ADMIN_PORTS", [port])
    monkeypatch.setattr(caddy_registry, "_resolved_admin_url", None)
    yield f"http://127.0.0.1:{port}", _Recorder.seen
    server.shutdown()

def test_every_admin_call_sends_an_origin_matching_the_admin_url(
    admin_server: tuple[str, list[tuple[str, str, str | None]]],
) -> None:
    url, seen = admin_server
    route = {"@id": "app-custom", "match": [], "handle": []}

    assert caddy_registry.register("demo", 8000, admin_url=url) is True
    assert caddy_registry.route_registered("app-demo", admin_url=url) is True
    caddy_registry.deregister("demo", admin_url=url)
    assert caddy_registry.register_route(route, admin_url=url) is True
    caddy_registry.delete_route("app-custom", admin_url=url)

    assert seen, "no requests reached the stub admin server"
    assert {origin for _, _, origin in seen} == {url}

def test_discovery_probes_the_loopback_port_with_an_origin_and_drops_the_retired_alias(
    admin_server: tuple[str, list[tuple[str, str, str | None]]],
) -> None:
    _, seen = admin_server

    resolved = caddy_registry.resolve_admin_url()

    assert resolved.startswith("http://127.0.0.1:")
    assert all(origin == resolved for _, _, origin in seen)
    assert ("DELETE", "/id/app-caddy-admin", resolved) in seen

def test_the_public_listener_alias_for_the_admin_api_is_gone() -> None:
    assert not hasattr(caddy_registry, "_register_admin_alias")
    assert not hasattr(caddy_registry, "_ADMIN_ALIAS_URL")

# ai: claude-sonnet-5 | 2026-09-29
class _WrongService(BaseHTTPRequestHandler):
    """An unrelated local service that happens to be listening on a
    candidate admin port -- answers every request, but with a 404 HTML page,
    not Caddy's JSON. Before the 2026-09-29 fix, _probe() treated any
    HTTPError (including this 404) as proof Caddy was found here."""

    def _answer_404(self) -> None:
        body = b"<html><body>Not Found</body></html>"
        self.send_response(404)
        self.send_header("Content-Type", "text/html")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    do_GET = do_POST = do_DELETE = _answer_404

    def log_message(self, *_args: object) -> None:
        pass

def test_discovery_skips_a_wrong_service_on_an_earlier_candidate_port(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    wrong_server = HTTPServer(("127.0.0.1", 0), _WrongService)
    threading.Thread(target=wrong_server.serve_forever, daemon=True).start()
    _Recorder.seen = []
    real_server = HTTPServer(("127.0.0.1", 0), _Recorder)
    threading.Thread(target=real_server.serve_forever, daemon=True).start()
    try:
        monkeypatch.setattr(
            caddy_registry,
            "_ADMIN_PORTS",
            [wrong_server.server_address[1], real_server.server_address[1]],
        )
        monkeypatch.setattr(caddy_registry, "_resolved_admin_url", None)

        resolved = caddy_registry.resolve_admin_url()

        assert resolved == f"http://127.0.0.1:{real_server.server_address[1]}"
    finally:
        wrong_server.shutdown()
        real_server.shutdown()

# ai: claude-opus-5-5 | 2026-11-12
def test_unreachable_admin_api_fallback_is_not_cached(monkeypatch: pytest.MonkeyPatch) -> None:
    """A Caddy that was down at app startup must still be found later."""
    monkeypatch.setattr(caddy_registry, "_ADMIN_PORTS", [1])
    monkeypatch.setattr(caddy_registry, "_resolved_admin_url", None)

    assert caddy_registry.resolve_admin_url() == "http://127.0.0.1:1"
    assert caddy_registry._resolved_admin_url is None

# ai: claude-opus-5-5 | 2026-11-12
def _wait_until(condition: Callable[[], bool], timeout: float = 2.0) -> bool:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if condition():
            return True
        time.sleep(0.01)
    return condition()

# ai: claude-opus-5-5 | 2026-11-12
def test_reconciler_reregisters_only_when_a_route_is_missing(monkeypatch: pytest.MonkeyPatch) -> None:
    present = {"app-a": True, "app-b": True}
    monkeypatch.setattr(caddy_registry, "route_registered", lambda route_id: present[route_id])
    calls: list[int] = []

    def register() -> None:
        calls.append(1)
        present["app-b"] = True

    reconciler = caddy_registry.RouteReconciler(["app-a", "app-b"], register, interval=0.01)
    reconciler.start()
    try:
        time.sleep(0.1)
        assert calls == []

        present["app-b"] = False
        assert _wait_until(lambda: len(calls) == 1)
        time.sleep(0.1)
        assert len(calls) == 1
    finally:
        reconciler.stop()

# ai: claude-opus-5-5 | 2026-11-12
def test_reconciler_never_registers_after_stop(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(caddy_registry, "route_registered", lambda _route_id: False)
    calls: list[int] = []
    reconciler = caddy_registry.RouteReconciler(["app-a"], lambda: calls.append(1), interval=0.01)
    reconciler.start()
    assert _wait_until(lambda: len(calls) > 0)

    reconciler.stop()
    stopped_at = len(calls)
    time.sleep(0.1)

    assert len(calls) == stopped_at

# ai: claude-sonnet-5 | 2026-11-29
def test_route_registered_treats_a_read_timeout_as_still_registered(monkeypatch: pytest.MonkeyPatch) -> None:
    """urlopen raises a bare TimeoutError (not URLError) when the response read
    times out; it must not escape into the reconciler thread. A timeout also
    confirms nothing about whether the route is actually gone, so -- unlike
    before this fix -- it must not be treated the same as a confirmed 404:
    see test_a_probe_timeout_never_touches_the_installed_route for why that
    distinction matters."""

    def _timeout(*_args: object, **_kwargs: object) -> None:
        raise TimeoutError("timed out")

    monkeypatch.setattr(caddy_registry.urllib.request, "urlopen", _timeout)

    assert caddy_registry.route_registered("app-x", admin_url="http://127.0.0.1:1") is True
    # register() can't tell either, so -- same as before this fix -- it still
    # declines rather than guessing.
    assert caddy_registry.register("x", 1, admin_url="http://127.0.0.1:1") is False
    caddy_registry.deregister("x", admin_url="http://127.0.0.1:1")


# ai: claude-sonnet-5 | 2026-11-29
def test_route_registered_is_false_only_on_a_confirmed_404(monkeypatch: pytest.MonkeyPatch) -> None:
    def _not_found(*_args: object, **_kwargs: object) -> None:
        raise urllib.error.HTTPError("http://x", 404, "Not Found", {}, None)  # type: ignore[arg-type]

    monkeypatch.setattr(caddy_registry.urllib.request, "urlopen", _not_found)

    assert caddy_registry.route_registered("app-x", admin_url="http://127.0.0.1:1") is False


# ai: claude-sonnet-5 | 2026-11-29
def test_a_probe_timeout_never_touches_the_installed_route(
    admin_server: tuple[str, list[tuple[str, str, str | None]]], monkeypatch: pytest.MonkeyPatch
) -> None:
    """The bug this guards against: re-registering after a probe timeout used
    to unconditionally delete the existing route first, then recreate it with
    a separate POST -- if that POST also failed (another transient blip is
    exactly when this matters), the previously healthy route was left offline
    until the next reconcile. Now a probe timeout makes register() decline
    outright, so the installed route is never touched by a DELETE, a PUT, or
    a POST."""
    url, seen = admin_server
    assert caddy_registry.register("demo", 8000, admin_url=url) is True
    seen.clear()

    def _timeout(*_args: object, **_kwargs: object) -> None:
        raise TimeoutError("timed out")

    monkeypatch.setattr(caddy_registry.urllib.request, "urlopen", _timeout)

    assert caddy_registry.register("demo", 9000, admin_url=url) is False
    assert seen == [], "a probe timeout must not send any DELETE/POST/PUT to the real admin API"


# ai: claude-sonnet-5-5 | 2026-12-16
def test_registering_an_existing_route_replaces_it_with_one_patch(
    admin_server: tuple[str, list[tuple[str, str, str | None]]],
) -> None:
    """Re-registering a route that's still there must be one atomic PATCH, never
    the old delete-then-separate-POST (see test_a_probe_timeout_never_touches_
    the_installed_route for why the gap between those two calls matters), and
    never PUT: Caddy treats PUT on an existing id as an insert and rejects it as
    a duplicate. This stub accepts any verb, so the verb itself is only proven
    against the real Caddy by test_re_registering_replaces_the_route_in_the_real_caddy."""
    url, seen = admin_server
    assert caddy_registry.register("demo", 8000, admin_url=url) is True
    seen.clear()

    assert caddy_registry.register("demo", 9000, admin_url=url) is True

    methods = [method for method, _path, _origin in seen]
    assert methods == ["GET", "PATCH"]


# ai: claude-sonnet-5-5 | 2026-12-16
def _real_caddy_admin_url() -> str:
    """The real dev Caddy's admin URL, or skip the test when it isn't running."""
    url = caddy_registry.resolve_admin_url()
    request = urllib.request.Request(f"{url}/config/", headers={"Origin": url})
    try:
        with urllib.request.urlopen(request, timeout=2):
            return url
    except OSError:
        pytest.skip("the shared dev Caddy is not running (cd ../infra && docker-compose up -d)")


# ai: claude-sonnet-5-5 | 2026-12-16
def test_re_registering_replaces_the_route_in_the_real_caddy(monkeypatch: pytest.MonkeyPatch) -> None:
    """The contract the stub server cannot check: the real admin API must accept
    the update. With PUT it answered 400 "duplicate ID" and register() returned
    False whenever the route already existed (e.g. a stale one after a crash)."""
    monkeypatch.setattr(caddy_registry, "_resolved_admin_url", None)
    url = _real_caddy_admin_url()
    route_id = "app-zt-common-contract-test"

    def route(port: int) -> dict[str, object]:
        return {
            "@id": route_id,
            "match": [{"host": ["zt-common-contract-test.localhost"]}],
            "handle": [{"handler": "reverse_proxy", "upstreams": [{"dial": f"host.docker.internal:{port}"}]}],
        }

    try:
        assert caddy_registry.register_route(route(59001), admin_url=url) is True
        assert caddy_registry.register_route(route(59002), admin_url=url) is True

        request = urllib.request.Request(f"{url}/id/{route_id}", headers={"Origin": url})
        with urllib.request.urlopen(request, timeout=3) as response:
            stored = json.loads(response.read())
        assert stored["handle"][0]["upstreams"][0]["dial"] == "host.docker.internal:59002"
        request = urllib.request.Request(f"{url}/config/apps/http/servers/dev/routes", headers={"Origin": url})
        with urllib.request.urlopen(request, timeout=3) as response:
            all_routes = json.loads(response.read())
        assert [r.get("@id") for r in all_routes].count(route_id) == 1, "route was duplicated"
    finally:
        caddy_registry.delete_route(route_id, admin_url=url)


# ai: claude-opus-5-5 | 2026-11-12
def test_reconciler_survives_an_error_in_one_pass(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(caddy_registry, "route_registered", lambda _route_id: False)
    calls: list[int] = []

    def register() -> None:
        calls.append(1)
        if len(calls) == 1:
            raise RuntimeError("boom")

    reconciler = caddy_registry.RouteReconciler(["app-a"], register, interval=0.01)
    reconciler.start()
    try:
        assert _wait_until(lambda: len(calls) >= 2)
    finally:
        reconciler.stop()
