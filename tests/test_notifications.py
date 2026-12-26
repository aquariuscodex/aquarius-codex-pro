"""Tests for SMTP email notifications: single send on QUIT error, single login on auth failure."""
from __future__ import annotations

import smtplib

import acx_core.notifications as notif


class _FakeSMTP:
    """Configurable fake SMTP server for testing SSL/STARTTLS and error paths."""

    def __init__(self, log: list, *, port: int, behavior: dict) -> None:
        self._log = log
        self._port = port
        self._behavior = behavior
        self._log.append(("connect", port))
        if port in behavior.get("connect_error_ports", ()):
            raise ConnectionRefusedError(f"Connection refused on port {port}")

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc_val, exc_tb):
        self._log.append(("quit", self._port))
        if self._behavior.get("quit_error") and exc_type is None:
            raise smtplib.SMTPServerDisconnected("Connection unexpectedly closed on QUIT")
        return False

    def ehlo(self):
        self._log.append(("ehlo", self._port))

    def starttls(self, context=None):
        self._log.append(("starttls", self._port))

    def login(self, user: str, password: str):
        self._log.append(("login", self._port, user, password))
        login_exc = self._behavior.get("login_error")
        if login_exc is not None:
            raise login_exc

    def send_message(self, msg):
        self._log.append(("send", self._port, msg.is_multipart()))
        send_exc = self._behavior.get("send_error")
        if send_exc is not None:
            raise send_exc
        if self._behavior.get("fail_multipart") and msg.is_multipart():
            raise OSError("Connection reset while sending attachment")


def _install_fake_smtp(monkeypatch, log: list, behavior: dict) -> None:
    def fake_ssl(host, port=465, **kwargs):
        return _FakeSMTP(log, port=port, behavior=behavior)

    def fake_tls(host, port=587, **kwargs):
        return _FakeSMTP(log, port=port, behavior=behavior)

    monkeypatch.setattr(smtplib, "SMTP_SSL", fake_ssl)
    monkeypatch.setattr(smtplib, "SMTP", fake_tls)
    monkeypatch.setenv("EMAIL_USER", "sender@example.test")
    monkeypatch.setenv("EMAIL_PASS", "abcd efgh ijkl mnop")


def test_quit_error_after_send_message_sends_only_one_email(monkeypatch, tmp_path):
    attachment = tmp_path / "report.txt"
    attachment.write_text("hello", encoding="utf-8")
    log: list = []
    _install_fake_smtp(monkeypatch, log, {"quit_error": True})

    notif.send_email_notification("Subject", "Body", attachments=[str(attachment)])

    sends = [e for e in log if e[0] == "send"]
    assert len(sends) == 1, f"Expected exactly 1 send, got {len(sends)}: {log}"


def test_auth_error_tries_login_only_once(monkeypatch, tmp_path):
    attachment = tmp_path / "report.txt"
    attachment.write_text("hello", encoding="utf-8")
    log: list = []
    _install_fake_smtp(
        monkeypatch,
        log,
        {"login_error": smtplib.SMTPAuthenticationError(535, b"Invalid credentials")},
    )

    notif.send_email_notification("Subject", "Body", attachments=[str(attachment)])

    logins = [e for e in log if e[0] == "login"]
    assert len(logins) == 1, f"Expected exactly 1 login attempt, got {len(logins)}: {log}"
    assert logins[0][3] == "abcdefghijklmnop"


def test_recipients_and_sender_refused_do_not_retry(monkeypatch, tmp_path):
    attachment = tmp_path / "report.txt"
    attachment.write_text("hello", encoding="utf-8")

    for exc in (
        smtplib.SMTPRecipientsRefused({"sender@example.test": (550, b"No such user")}),
        smtplib.SMTPSenderRefused(550, b"Sender rejected", "sender@example.test"),
    ):
        log: list = []
        _install_fake_smtp(monkeypatch, log, {"send_error": exc})
        notif.send_email_notification("Subject", "Body", attachments=[str(attachment)])
        sends = [e for e in log if e[0] == "send"]
        assert len(sends) == 1, f"Expected 1 send attempt for {type(exc).__name__}, got {len(sends)}: {log}"


def test_attachment_send_failure_retries_plain_text(monkeypatch, tmp_path):
    attachment = tmp_path / "report.txt"
    attachment.write_text("hello", encoding="utf-8")
    log: list = []
    _install_fake_smtp(monkeypatch, log, {"fail_multipart": True})

    notif.send_email_notification("Subject", "Body", attachments=[str(attachment)])

    sends = [e for e in log if e[0] == "send"]
    assert sends == [("send", 465, True), ("send", 465, False)]


def test_port_465_connection_failure_falls_back_to_587(monkeypatch):
    log: list = []
    _install_fake_smtp(monkeypatch, log, {"connect_error_ports": (465,)})

    notif.send_email_notification("Subject", "Body")

    sends = [e for e in log if e[0] == "send"]
    assert sends == [("send", 587, False)]
    assert ("starttls", 587) in log
