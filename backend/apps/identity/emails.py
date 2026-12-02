"""Emails sent by the identity app.

They carry no health data: a link or a short notice, never a health value or a role.
Failures are logged without the address and never break the request that caused them.
"""

from urllib.parse import urlencode

from django.conf import settings

from apps.common.mail import send_after_commit

PRODUCT = "Health Buddy"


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
    send_after_commit("verification", to, f"Confirm your email for {PRODUCT}", body)


def send_duplicate_registration_notice(*, to: str) -> None:
    body = (
        f"Someone tried to create a {PRODUCT} account with this email address, "
        "but an account already exists.\n\n"
        "If it was you, sign in instead. If you have not confirmed your email yet, "
        "ask for a new confirmation link on the sign-in page.\n\n"
        "If it was not you, you can ignore this message. Nothing has changed on your account."
    )
    send_after_commit("duplicate-registration", to, f"{PRODUCT}: you already have an account", body)
