# =============================================================================
# Copyright (c) 2026 ZombieTech LLC. All rights reserved.
#
# SPDX-License-Identifier: PolyForm-Strict-1.0.0
# See LICENSE in the project root for the full terms.
#
# Licensing inquiries: license@zombietech.biz
# =============================================================================
# ai: claude-opus-5-5 | 2026-11-19

from __future__ import annotations

import json
import smtplib
import socket
import ssl
import time
import urllib.error
import urllib.parse
import urllib.request
import uuid
from email.message import EmailMessage
from typing import ClassVar

import pytest

from zt_common import smtp
from zt_common.smtp import SmtpConfig, SmtpDeliveryError, send_email

# ../infra's MailHog, as docker-compose.yml maps it to the host.
_MAILHOG_SMTP_PORT = 11025
_MAILHOG_API = "http://127.0.0.1:8890/api/v2"


class _FakeSmtp:
    """Records what send_email does with the connection. fail_on maps a call
    name to the exception it should raise, for exercising send_email's
    definite-failure vs. accepted-then-teardown-failure paths."""

    instances: ClassVar[list[_FakeSmtp]] = []
    fail_on: ClassVar[dict[str, Exception]] = {}

    def __init__(self, host: str, port: int, timeout: float) -> None:
        self.host, self.port, self.timeout = host, port, timeout
        self.calls: list[str] = []
        self.sent: list[EmailMessage] = []
        self.starttls_context: ssl.SSLContext | None = None
        _FakeSmtp.instances.append(self)

    def _maybe_fail(self, call: str) -> None:
        if call in _FakeSmtp.fail_on:
            raise _FakeSmtp.fail_on[call]

    def starttls(self, *, context: ssl.SSLContext | None = None) -> None:
        self.calls.append("starttls")
        self.starttls_context = context
        self._maybe_fail("starttls")

    def login(self, user: str, password: str) -> None:
        self.calls.append(f"login:{user}:{password}")
        self._maybe_fail("login")

    def send_message(self, message: EmailMessage) -> None:
        self._maybe_fail("send_message")
        self.sent.append(message)

    def quit(self) -> None:
        self.calls.append("quit")
        self._maybe_fail("quit")

    def close(self) -> None:
        self.calls.append("close")


@pytest.fixture
def fake_smtp(monkeypatch: pytest.MonkeyPatch) -> type[_FakeSmtp]:
    _FakeSmtp.instances = []
    _FakeSmtp.fail_on = {}
    monkeypatch.setattr(smtp.smtplib, "SMTP", _FakeSmtp)
    return _FakeSmtp


def _config(**overrides: object) -> SmtpConfig:
    values: dict[str, object] = {"host": "smtp.example.com", "port": 587, "from_address": "noreply@app.local"}
    values.update(overrides)
    return SmtpConfig(**values)  # type: ignore[arg-type]


def test_sends_the_message_with_starttls_and_login(fake_smtp: type[_FakeSmtp]) -> None:
    send_email(_config(user="relay-user", password="s3cret", use_tls=True), to="a@example.com",
               subject="Subject line", body_text="Body text")

    (conn,) = fake_smtp.instances
    assert (conn.host, conn.port, conn.timeout) == ("smtp.example.com", 587, smtp.DEFAULT_TIMEOUT_SECONDS)
    assert conn.calls == ["starttls", "login:relay-user:s3cret", "quit"]
    # ai: claude-sonnet-5 | 2026-11-28 -- starttls() with no context silently
    # skips certificate and hostname verification (CVE-class smtplib footgun);
    # this is the regression test for passing a verifying context explicitly.
    assert conn.starttls_context is not None
    assert conn.starttls_context.verify_mode == ssl.CERT_REQUIRED
    assert conn.starttls_context.check_hostname is True
    (message,) = conn.sent
    assert message["From"] == "noreply@app.local"
    assert message["To"] == "a@example.com"
    assert message["Subject"] == "Subject line"
    assert message.get_content().strip() == "Body text"


def test_no_tls_and_no_user_skips_both(fake_smtp: type[_FakeSmtp]) -> None:
    send_email(_config(), to="a@example.com", subject="s", body_text="b")

    assert fake_smtp.instances[0].calls == ["quit"]


def test_password_is_not_in_the_config_repr() -> None:
    assert "s3cret" not in repr(_config(password="s3cret"))


@pytest.mark.parametrize(
    ("error", "reason"),
    [
        (socket.gaierror(-2, "Name or service not known"), "the host name could not be found"),
        (smtplib.SMTPAuthenticationError(535, b"bad credentials"), "rejected the SMTP user name or password"),
        (ConnectionRefusedError(), "nothing is accepting connections at that host and port"),
        (TimeoutError(), "the connection timed out"),
        (smtplib.SMTPServerDisconnected("gone"), "SMTPServerDisconnected: gone"),
    ],
)
def test_failures_become_smtp_delivery_errors_naming_relay_and_reason(
    monkeypatch: pytest.MonkeyPatch, error: Exception, reason: str
) -> None:
    def _failing_smtp(*_args: object, **_kwargs: object) -> None:
        raise error

    monkeypatch.setattr(smtp.smtplib, "SMTP", _failing_smtp)

    with pytest.raises(SmtpDeliveryError) as excinfo:
        send_email(_config(host=" smtp.example.com", password="s3cret"), to="a@example.com",
                   subject="s", body_text="b")

    message = str(excinfo.value)
    assert "' smtp.example.com' port 587" in message  # repr() exposes the stray space
    assert reason in message
    assert "s3cret" not in message
    assert isinstance(excinfo.value, OSError)


# ai: claude-sonnet-5 | 2026-11-29
# 2026-11-28 full review, Medium finding: a QUIT failure after send_message()
# had already returned used to be reported as a delivery failure like any
# other, so a caller that retries on error (every digest/verification sender
# here does) resent mail the relay had already fully accepted.
def test_a_teardown_failure_after_acceptance_is_not_reported_as_a_delivery_failure(
    fake_smtp: type[_FakeSmtp], caplog: pytest.LogCaptureFixture
) -> None:
    fake_smtp.fail_on = {"quit": smtplib.SMTPServerDisconnected("gone")}

    send_email(_config(), to="a@example.com", subject="s", body_text="b")  # must not raise

    (conn,) = fake_smtp.instances
    assert len(conn.sent) == 1
    assert "accepted the message" in caplog.text


def test_a_send_failure_is_reported_and_closes_without_quitting(fake_smtp: type[_FakeSmtp]) -> None:
    fake_smtp.fail_on = {"send_message": smtplib.SMTPDataError(451, b"temporary failure")}

    with pytest.raises(SmtpDeliveryError):
        send_email(_config(), to="a@example.com", subject="s", body_text="b")

    (conn,) = fake_smtp.instances
    assert conn.sent == []
    assert conn.calls == ["close"]


def test_unreachable_relay_fails_within_the_timeout() -> None:
    """A real connection to a port nothing listens on comes back quickly as an
    SmtpDeliveryError: no hidden retries stretch the call."""
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        free_port = probe.getsockname()[1]

    started = time.monotonic()
    with pytest.raises(SmtpDeliveryError):
        send_email(_config(host="127.0.0.1", port=free_port, timeout_seconds=2.0),
                   to="a@example.com", subject="s", body_text="b")
    assert time.monotonic() - started < 3.0


def _mailhog_messages_to(address: str) -> list[dict[str, object]]:
    query = urllib.parse.urlencode({"kind": "to", "query": address})
    with urllib.request.urlopen(f"{_MAILHOG_API}/search?{query}", timeout=5) as response:
        return json.load(response)["items"]


def _mailhog_running() -> bool:
    try:
        with urllib.request.urlopen(f"{_MAILHOG_API}/messages?limit=1", timeout=2):
            return True
    except (urllib.error.URLError, TimeoutError):
        return False


@pytest.mark.skipif(not _mailhog_running(), reason="../infra MailHog is not running")
def test_delivers_through_a_real_smtp_relay() -> None:
    """Crosses the real boundary: an actual SMTP conversation with MailHog, then the
    message read back through MailHog's API."""
    recipient = f"zt-common-test-{uuid.uuid4().hex}@example.com"

    send_email(SmtpConfig(host="127.0.0.1", port=_MAILHOG_SMTP_PORT, from_address="noreply@zt-common.test"),
               to=recipient, subject="zt-common SMTP test", body_text="Delivered through MailHog.")

    (item,) = _mailhog_messages_to(recipient)
    headers = item["Content"]["Headers"]  # type: ignore[index]
    assert headers["Subject"] == ["zt-common SMTP test"]
    assert headers["From"] == ["noreply@zt-common.test"]
    assert "Delivered through MailHog." in item["Content"]["Body"]  # type: ignore[index]
