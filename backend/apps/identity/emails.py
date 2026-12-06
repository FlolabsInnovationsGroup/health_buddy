"""Emails sent by the identity app.

They carry no health data: a link or a short notice, never a health value or a role.
Failures are logged without the address and never break the request that caused them.
"""

import logging
from collections.abc import Callable
from urllib.parse import urlencode

from django.conf import settings
from django.core.mail import send_mail
from django.db import transaction

logger = logging.getLogger(__name__)

PRODUCT = "Health Buddy"


def _send_after_commit(kind: str, to: str, subject: str, body: str) -> None:
    def send() -> None:
        try:
            send_mail(subject, body, None, [to], fail_silently=False)
        except Exception:
            # No exc_info and no address: provider errors often echo the recipient.
            logger.error("Could not send %s email", kind)

    _run_on_commit(send)


def _run_on_commit(func: Callable[[], None]) -> None:
    # Only send once the database change is saved, so a rolled-back request sends nothing.
    transaction.on_commit(func)


def verification_url(token: str) -> str:
    base = settings.FRONTEND_BASE_URL.rstrip("/")
    return f"{base}/verify-email?{urlencode({'token': token})}"


def send_verification_email(*, to: str, token: str) -> None:
    hours = settings.EMAIL_VERIFICATION_HOURS
    body = (
        f"Welcome to {PRODUCT}.\n\n"
        "Confirm your email address to finish creating your account:\n\n"
        f"{verification_url(token)}\n\n"
        f"The link works once and expires in {hours} hours. "
        "If you did not create an account, you can ignore this message."
    )
    _send_after_commit("verification", to, f"Confirm your email for {PRODUCT}", body)


def send_duplicate_registration_notice(*, to: str) -> None:
    body = (
        f"Someone tried to create a {PRODUCT} account with this email address, "
        "but an account already exists.\n\n"
        "If it was you, sign in instead. If you have not confirmed your email yet, "
        "ask for a new confirmation link on the sign-in page.\n\n"
        "If it was not you, you can ignore this message. Nothing has changed on your account."
    )
    _send_after_commit(
        "duplicate-registration", to, f"{PRODUCT}: you already have an account", body
    )
