"""Outgoing email over SMTP with STARTTLS (e.g. Gmail with an app password)."""

import smtplib
from email.message import EmailMessage

from draupnir.config import EmailSettings
from draupnir.models.errors import AnalysisError

TIMEOUT_SECONDS = 30


def send(settings: EmailSettings, subject: str, text: str, html: str, to: str | None = None) -> None:
    """Send one message with a plain-text part and an HTML alternative to `to`, else `settings.to`."""
    message = EmailMessage()
    message["Subject"] = subject
    message["From"] = settings.user
    message["To"] = to or settings.to
    message.set_content(text)
    message.add_alternative(html, subtype="html")
    try:
        with smtplib.SMTP(settings.host, settings.port, timeout=TIMEOUT_SECONDS) as smtp:
            smtp.starttls()
            smtp.login(settings.user, settings.password)
            smtp.send_message(message)
    except smtplib.SMTPAuthenticationError:
        raise AnalysisError("The email server refused the login: check DRAUPNIR_SMTP_USER and "
                            "DRAUPNIR_SMTP_PASSWORD (Gmail needs an app password).") from None
    except (smtplib.SMTPException, OSError) as exc:
        raise AnalysisError(f"Could not send the email: {exc}") from exc
