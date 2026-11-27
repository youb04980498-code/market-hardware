"""SMTP delivery of the confirmation e-mails (step 21, ADR 0027). Locally the server is Mailpit."""
import smtplib

from ..core.config import mail_settings


class MailUnavailable(RuntimeError):
    """The SMTP server could not be reached or refused the message: the delivery is retried later."""


class Mailer:
    def __init__(self, settings=None):
        self.settings = settings or mail_settings()

    def send(self, message):
        try:
            with smtplib.SMTP(self.settings['host'], self.settings['port'], timeout=self.settings['timeout']) as smtp:
                smtp.send_message(message)
        except (OSError, smtplib.SMTPException) as exc:
            raise MailUnavailable(type(exc).__name__) from None
