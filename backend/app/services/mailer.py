"""Outgoing email through the platform's SMTP settings (SMTP_* in the environment)."""
import logging
from email.message import EmailMessage

import aiosmtplib

from app.core.config import settings

logger = logging.getLogger(__name__)


def smtp_host(raw: str) -> str:
    """A bare hostname, even if a URL was pasted ("https://smtp.gmail.com/")."""
    host = raw.strip()
    for prefix in ("https://", "http://", "smtps://", "smtp://"):
        if host.lower().startswith(prefix):
            host = host[len(prefix):]
    return host.split("/")[0].strip()


def transport_kwargs() -> dict:
    implicit_tls = settings.SMTP_PORT == 465
    return {
        "hostname": smtp_host(settings.SMTP_HOST),
        "port": settings.SMTP_PORT,
        "username": settings.SMTP_USERNAME or None,
        "password": settings.SMTP_PASSWORD or None,
        "use_tls": implicit_tls and settings.SMTP_USE_TLS,
        "start_tls": (not implicit_tls) and settings.SMTP_USE_TLS,
        "timeout": 20,
    }


async def send_email(to: str, subject: str, text: str) -> None:
    """Send a plain-text email. Raises if SMTP isn't configured or the server refuses it."""
    if not settings.mail_configured:
        raise RuntimeError("Outgoing email is not configured (SMTP_HOST / SMTP_FROM).")
    msg = EmailMessage()
    msg["From"] = settings.SMTP_FROM.strip() or settings.SMTP_USERNAME.strip()
    msg["To"] = to
    msg["Subject"] = subject
    msg.set_content(text)
    await aiosmtplib.send(msg, **transport_kwargs())


async def send_reset_code(to: str, code: str, minutes: int) -> None:
    """Email a password reset code. Runs after the response is sent; a failure is logged
    (without the code) so it never tells the caller whether the email has an account."""
    try:
        await send_email(
            to,
            "Your password reset code",
            f"Your password reset code is {code}\n\n"
            f"It works for {minutes} minutes. Enter it on the Reset Password page with your new password.\n\n"
            "If you didn't ask to reset your password, ignore this email; your password hasn't changed.\n",
        )
    except Exception as exc:  # noqa: BLE001 — logged, never shown to the requester
        logger.error("Password reset email could not be sent: %s", exc)
