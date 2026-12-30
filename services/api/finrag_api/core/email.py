"""SMTP delivery for authentication messages."""

import asyncio
import smtplib
import ssl
from email.message import EmailMessage

from finrag_api.core.config import Settings


class EmailDeliveryError(RuntimeError):
    """Raised when the configured SMTP server cannot deliver a message."""


class SMTPEmailSender:
    def __init__(self, settings: Settings) -> None:
        if not settings.email_delivery_configured:
            raise EmailDeliveryError("Email delivery is not configured")
        self._settings = settings

    async def send(self, recipient: str, subject: str, body: str) -> None:
        await asyncio.to_thread(self._send_sync, recipient, subject, body)

    def _send_sync(self, recipient: str, subject: str, body: str) -> None:
        settings = self._settings
        if not settings.smtp_host or not settings.smtp_from_email:
            raise EmailDeliveryError("Email delivery is not configured")
        message = EmailMessage()
        message["From"] = settings.smtp_from_email
        message["To"] = recipient
        message["Subject"] = subject
        message.set_content(body)
        try:
            with smtplib.SMTP(
                settings.smtp_host,
                settings.smtp_port,
                timeout=settings.smtp_timeout_seconds,
            ) as client:
                client.starttls(context=ssl.create_default_context())
                if settings.smtp_username and settings.smtp_password:
                    client.login(
                        settings.smtp_username,
                        settings.smtp_password.get_secret_value(),
                    )
                client.send_message(message)
        except (OSError, smtplib.SMTPException) as exc:
            raise EmailDeliveryError("SMTP delivery failed") from exc
