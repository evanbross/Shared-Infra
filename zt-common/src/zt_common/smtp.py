# =============================================================================
# Copyright (c) 2026 ZombieTech LLC. All rights reserved.
#
# SPDX-License-Identifier: PolyForm-Strict-1.0.0
# See LICENSE in the project root for the full terms.
#
# Licensing inquiries: license@zombietech.biz
# =============================================================================
# ai: claude-opus-5-5 | 2026-11-19

"""Send plain-text email through one SMTP relay.

For system email an app sends on its own behalf (account verification, password
resets, digests) to addresses nobody has connected anything to. Each app loads its
relay settings however it stores them (database settings, .env) and passes an
SmtpConfig in; nothing here reads configuration.

Locally the relay is ../infra's MailHog (smtp://localhost:11025 from the host); read
what was sent at http://mailhog.localhost. Nothing is delivered for real.

Usage:
    from zt_common.smtp import SmtpConfig, SmtpDeliveryError, send_email

    config = SmtpConfig(host="localhost", port=11025, from_address="noreply@app.local")
    try:
        send_email(config, to="person@example.com", subject="Hi", body_text="Hello.")
    except SmtpDeliveryError as exc:
        ...  # str(exc) names the relay and the reason, never the password
"""

from __future__ import annotations

import logging
import smtplib
import socket
import ssl
from dataclasses import dataclass, field
from email.message import EmailMessage

logger = logging.getLogger(__name__)

# Fail fast: a caller (a request handler, a digest task) is waiting on the send.
# smtplib has no retry policy of its own, so one attempt is all a call ever makes:
# the worst case is this timeout per network step, not a multiple of it.
DEFAULT_TIMEOUT_SECONDS = 10.0


@dataclass(frozen=True)
class SmtpConfig:
    """Where and how to send. `use_tls` upgrades the connection with STARTTLS;
    `user` empty means the relay takes mail without logging in (e.g. MailHog)."""

    host: str
    port: int
    from_address: str
    user: str = ""
    password: str = field(default="", repr=False)
    use_tls: bool = False
    timeout_seconds: float = DEFAULT_TIMEOUT_SECONDS

    @property
    def relay(self) -> str:
        # The host is quoted with repr() so stray whitespace in a saved setting
        # shows up in an error instead of hiding in it.
        return f"{self.host!r} port {self.port}"


class SmtpDeliveryError(OSError):
    """Sending through the SMTP relay failed. The message names the relay and the
    reason (e.g. the host name could not be found) but never the password, so it
    can be shown to an admin. An OSError, so `except OSError` callers catch it."""


# ai: claude-sonnet-5 | 2026-11-29 -- previously the whole conversation, including
# the __exit__-triggered QUIT, ran inside one try/except: a QUIT that got a bad
# response (SMTPResponseException, an SMTPException subclass) after send_message()
# had already returned was reported as a delivery failure like any other. A
# caller that retries on error (every digest/verification sender here does) then
# resent mail the relay had already fully accepted. Once send_message() returns,
# the relay has accepted the message and delivery has happened; only a failure
# before that point is a real delivery failure.
def send_email(config: SmtpConfig, *, to: str, subject: str, body_text: str) -> None:
    """Send one plain-text email. Raises SmtpDeliveryError when the relay never
    accepted the message -- callers may retry safely. Once send_message() below
    returns, the relay has accepted it and the mail has gone out; a failure
    tearing the connection down after that point is logged but never raised as
    SmtpDeliveryError, so a caller that retries on error doesn't resend mail
    that already went out."""
    message = EmailMessage()
    message["Subject"] = subject
    message["From"] = config.from_address
    message["To"] = to
    message.set_content(body_text)

    try:
        smtp = smtplib.SMTP(config.host, config.port, timeout=config.timeout_seconds)
    except (OSError, smtplib.SMTPException) as exc:
        logger.exception("SMTP connection to %s failed", config.relay)
        raise SmtpDeliveryError(
            f"Could not send through the SMTP relay {config.relay}: {describe_failure(exc)}"
        ) from exc

    try:
        if config.use_tls:
            # ai: claude-sonnet-5 | 2026-11-28 -- smtplib.starttls() with no
            # context defaults to ssl._create_stdlib_context(), which has
            # CERT_NONE and check_hostname=False: it encrypts the connection
            # without checking who's on the other end. A verifying context
            # catches a relay impersonated on the network before relay
            # credentials and message contents go out over it.
            smtp.starttls(context=ssl.create_default_context())
        if config.user:
            smtp.login(config.user, config.password)
        smtp.send_message(message)
    except (OSError, smtplib.SMTPException) as exc:
        logger.exception("SMTP delivery to %s through %s failed", to, config.relay)
        try:
            smtp.close()
        except (OSError, smtplib.SMTPException):
            pass
        raise SmtpDeliveryError(
            f"Could not send through the SMTP relay {config.relay}: {describe_failure(exc)}"
        ) from exc

    try:
        smtp.quit()
    except (OSError, smtplib.SMTPException) as exc:
        logger.warning(
            "SMTP relay %s accepted the message to %s, but closing the connection"
            " afterward failed (%s); the message was still sent",
            config.relay, to, describe_failure(exc),
        )


def describe_failure(exc: BaseException) -> str:
    """A short reason an admin can act on, for the common failures."""
    if isinstance(exc, socket.gaierror):
        return f"the host name could not be found ({exc})"
    if isinstance(exc, smtplib.SMTPAuthenticationError):
        return "the relay rejected the SMTP user name or password"
    if isinstance(exc, ConnectionRefusedError):
        return "nothing is accepting connections at that host and port"
    if isinstance(exc, TimeoutError):
        return "the connection timed out"
    return f"{type(exc).__name__}: {exc}"
