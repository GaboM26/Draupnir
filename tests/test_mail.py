import smtplib

import pytest

from draupnir.clients import mail
from draupnir.config import EmailSettings, Settings
from draupnir.models.errors import AnalysisError

SETTINGS = EmailSettings("smtp.example.com", 587, "me@example.com", "secret", "you@example.com")


class FakeSMTP:
    sent = []

    def __init__(self, host, port, timeout):
        self.calls = [("connect", host, port)]

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def starttls(self):
        self.calls.append("starttls")

    def login(self, user, password):
        if password != "secret":
            raise smtplib.SMTPAuthenticationError(535, b"bad credentials")
        self.calls.append("login")

    def send_message(self, message):
        FakeSMTP.sent.append((self.calls, message))


def test_send_uses_starttls_and_both_parts(monkeypatch):
    monkeypatch.setattr(smtplib, "SMTP", FakeSMTP)
    mail.send(SETTINGS, "Subject", "plain body", "<p>html body</p>")
    calls, message = FakeSMTP.sent[-1]
    assert calls == [("connect", "smtp.example.com", 587), "starttls", "login"]
    assert message["To"] == "you@example.com" and message["Subject"] == "Subject"
    assert {part.get_content_type() for part in message.iter_parts()} == {"text/plain", "text/html"}


def test_bad_login_is_a_readable_error(monkeypatch):
    monkeypatch.setattr(smtplib, "SMTP", FakeSMTP)
    with pytest.raises(AnalysisError, match="app password"):
        mail.send(EmailSettings("h", 587, "u", "wrong", "t"), "s", "t", "h")


def test_require_email_names_missing_settings():
    with pytest.raises(RuntimeError, match="DRAUPNIR_SMTP_PASSWORD, DRAUPNIR_EMAIL_TO"):
        Settings(sec_user_agent=None, smtp_user="me@example.com").require_email()
    assert "secret" not in repr(SETTINGS)
    assert "secret" not in repr(Settings(sec_user_agent=None, smtp_password="secret"))


def test_send_to_given_address(monkeypatch):
    monkeypatch.setattr(smtplib, "SMTP", FakeSMTP)
    mail.send(SETTINGS, "Subject", "plain", "<p>html</p>", "other@example.com")
    assert FakeSMTP.sent[-1][1]["To"] == "other@example.com"
