"""Sending email safely. Every app that sends email goes through here."""

import logging

from django.core.mail import send_mail
from django.db import transaction

logger = logging.getLogger(__name__)


def send_after_commit(kind: str, to: str, subject: str, body: str) -> None:
    """Send once the database change is saved, so a rolled-back request sends nothing.

    A failed send never breaks the request. It is logged without the address (provider
    errors often echo the recipient) and without a stack trace.
    """

    def send() -> None:
        try:
            send_mail(subject, body, None, [to], fail_silently=False)
        except Exception:
            logger.error("Could not send %s email", kind)

    transaction.on_commit(send)
