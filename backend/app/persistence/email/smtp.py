"""Outgoing email over SMTP (used for password-reset links)."""

import logging
import smtplib
from email.message import EmailMessage

from app.core.config import get_settings

log = logging.getLogger(__name__)


def send_email(to: str, subject: str, body: str) -> None:
    settings = get_settings()
    if not settings.smtp_host:
        if settings.is_production:
            log.error("SMTP is not configured; email to %s was not sent.", to)
        else:
            # Development fallback: print the message so the reset link can be used locally.
            log.warning("SMTP not configured. Email to %s\nSubject: %s\n%s", to, subject, body)
        return
    msg = EmailMessage()
    msg["From"] = settings.smtp_from
    msg["To"] = to
    msg["Subject"] = subject
    msg.set_content(body)
    try:
        with smtplib.SMTP(settings.smtp_host, settings.smtp_port, timeout=20) as smtp:
            if settings.smtp_starttls:
                smtp.starttls()
            if settings.smtp_username:
                smtp.login(settings.smtp_username, settings.smtp_password)
            smtp.send_message(msg)
    except (smtplib.SMTPException, OSError):
        # Never surface delivery errors to the requester (the reset response must not reveal
        # whether the account exists); record them for operators instead.
        log.exception("Failed to send email to %s", to)
