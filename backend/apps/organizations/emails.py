"""Emails sent by the organizations app. No health data, only who invited whom to what."""

from urllib.parse import urlencode

from django.conf import settings

from apps.common.mail import send_after_commit

PRODUCT = "Health Buddy"


def invitation_url(token: str) -> str:
    base = settings.FRONTEND_BASE_URL.rstrip("/")
    return f"{base}/accept-invitation?{urlencode({'token': token})}"


def send_invitation_email(
    *, to: str, token: str, organization_name: str, team_name: str, role: str
):
    days = settings.INVITATION_DAYS
    body = (
        f"You have been invited to join {team_name} at {organization_name} on {PRODUCT} "
        f"as a {role}.\n\n"
        "To accept, sign in with this email address (or create an account with it) and open:\n\n"
        f"{invitation_url(token)}\n\n"
        f"The invitation works once and expires in {days} days. "
        "Accepting it does not share any of your health data. "
        "If you were not expecting this, you can ignore this message."
    )
    send_after_commit(
        "invitation", to, f"You are invited to {organization_name} on {PRODUCT}", body
    )
