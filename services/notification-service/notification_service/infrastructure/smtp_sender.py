"""ACL до поштового сервера (SMTP, у демо - Mailpit): домен не знає про протокол."""
import asyncio
import os
import smtplib
from email.message import EmailMessage

SMTP_HOST = os.getenv("SMTP_HOST", "mailpit")
SMTP_PORT = int(os.getenv("SMTP_PORT", "1025"))
MAIL_FROM = os.getenv("MAIL_FROM", "Online Cinema <no-reply@cinema.local>")
TIMEOUT = 5


class SendFailed(Exception):
    """Лист не прийнято поштовим сервером."""


def _send(recipient: str, subject: str, body: str, message_id: str) -> None:
    message = EmailMessage()
    message["From"], message["To"], message["Subject"] = MAIL_FROM, recipient, subject
    message["Message-ID"] = f"<{message_id}@cinema.local>"  # той самий id при повторі
    message.set_content(body)
    with smtplib.SMTP(SMTP_HOST, SMTP_PORT, timeout=TIMEOUT) as smtp:
        smtp.send_message(message)


async def send(recipient: str, subject: str, body: str, message_id: str) -> None:
    try:
        await asyncio.to_thread(_send, recipient, subject, body, message_id)
    except (smtplib.SMTPException, OSError) as exc:
        raise SendFailed(repr(exc)) from exc
