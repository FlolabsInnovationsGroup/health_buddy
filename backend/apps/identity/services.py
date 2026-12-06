"""Public interface of the identity app. Other apps call these functions, not the models."""

import uuid

from django.conf import settings
from django.contrib.auth.password_validation import validate_password
from django.core import signing
from django.core.exceptions import ValidationError
from django.db import IntegrityError, transaction
from django.utils import timezone

from . import emails
from .models import Subject, SubjectLink, User

EMAIL_VERIFICATION_SALT = "identity.email-verification"


class AdultAttestationRequired(Exception):
    """The person did not confirm they are 18 or older."""


class EmailAlreadyRegistered(Exception):
    """An account with this email already exists."""


class InvalidVerificationToken(Exception):
    """The verification link is forged, expired, already used, or not usable by this account."""


@transaction.atomic
def register_user(
    *, email: str, password: str, adult_attested: bool, display_name: str = ""
) -> User:
    """Create a user and their pseudonymous subject.

    Raises AdultAttestationRequired, EmailAlreadyRegistered, or
    django.core.exceptions.ValidationError when the password is rejected.
    """
    if adult_attested is not True:
        raise AdultAttestationRequired
    email = email.strip().lower()
    candidate = User(email=email, display_name=display_name)
    validate_password(password, user=candidate)
    try:
        # Savepoint, so a duplicate does not poison the surrounding request transaction.
        with transaction.atomic():
            user = User.objects.create_user(
                email=email,
                password=password,
                display_name=display_name,
                adult_attested_at=timezone.now(),
            )
    except IntegrityError as exc:
        raise EmailAlreadyRegistered from exc
    SubjectLink.objects.create(user=user, subject=Subject.objects.create())
    send_verification_email(user)
    return user


def _make_verification_token(user: User) -> str:
    # Signed and time-limited. It holds only the user id, so nothing personal sits in a URL.
    return signing.dumps({"u": str(user.pk)}, salt=EMAIL_VERIFICATION_SALT)


def send_verification_email(user: User) -> None:
    """Email a fresh verification link, once the surrounding transaction commits."""
    emails.send_verification_email(to=user.email, token=_make_verification_token(user))


@transaction.atomic
def verify_email(token: str) -> User:
    """Mark the email verified. A token works once: after that the account is verified.

    Raises InvalidVerificationToken. The caller never learns which check failed.
    """
    try:
        payload = signing.loads(
            token,
            salt=EMAIL_VERIFICATION_SALT,
            max_age=settings.EMAIL_VERIFICATION_HOURS * 3600,
        )
        user = User.objects.select_for_update().get(pk=payload["u"], is_active=True)
    except (
        signing.BadSignature,
        KeyError,
        TypeError,
        ValueError,
        ValidationError,
        User.DoesNotExist,
    ):
        raise InvalidVerificationToken from None
    if user.email_verified_at is not None:
        raise InvalidVerificationToken
    user.email_verified_at = timezone.now()
    user.save(update_fields=["email_verified_at"])
    return user


def resend_verification_email(email: str) -> None:
    """Send a new link if this address belongs to an active, unverified account.

    Does nothing otherwise, and gives the caller no way to tell which case it was.
    """
    user = User.objects.filter(
        email=email.strip().lower(), is_active=True, email_verified_at__isnull=True
    ).first()
    if user is not None:
        send_verification_email(user)


def notify_duplicate_registration(email: str) -> None:
    """Tell the owner of an existing account that someone tried to register their address."""
    emails.send_duplicate_registration_notice(to=email.strip().lower())


def get_subject_id_for_user(user: User) -> uuid.UUID:
    """The subject id for a user. Raises SubjectLink.DoesNotExist if there is none."""
    return SubjectLink.objects.values_list("subject_id", flat=True).get(user_id=user.pk)
