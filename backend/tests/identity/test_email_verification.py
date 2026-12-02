import logging
import re
from unittest import mock
from urllib.parse import parse_qs, urlparse

import pytest
from django.core import mail
from django.core.cache import cache
from django.utils import timezone
from rest_framework.test import APIClient

from apps.identity import services
from apps.identity.models import User

PASSWORD = "a-long-test-passphrase-42"
REGISTER = "/api/v1/auth/register/"
TOKEN = "/api/v1/auth/token/"
VERIFY = "/api/v1/auth/verify-email/"
RESEND = "/api/v1/auth/resend-verification/"

pytestmark = pytest.mark.django_db


@pytest.fixture
def api():
    return APIClient()


@pytest.fixture
def commit(django_capture_on_commit_callbacks):
    """Run on_commit callbacks (emails are sent only after the database change is saved)."""
    return lambda: django_capture_on_commit_callbacks(execute=True)


def register(api, email="ada@example.com"):
    return api.post(
        REGISTER,
        {"email": email, "password": PASSWORD, "display_name": "Ada", "adult_attested": True},
        format="json",
    )


def sign_in(api, email="ada@example.com", password=PASSWORD):
    return api.post(TOKEN, {"email": email, "password": password}, format="json")


def token_from(message) -> str:
    """Read the token out of the link the way a browser would, decoding the query string."""
    match = re.search(r"https?://\S+", message.body)
    assert match, message.body
    return parse_qs(urlparse(match.group(0)).query)["token"][0]


def registered_with_token(api, commit):
    with commit():
        assert register(api).status_code == 201
    return token_from(mail.outbox[-1])


# --- registration sends a link ---------------------------------------------------


def test_register_leaves_the_email_unverified_and_sends_one_link(api, commit):
    with commit():
        assert register(api).status_code == 201
    assert User.objects.get().email_verified_at is None
    assert len(mail.outbox) == 1
    message = mail.outbox[0]
    assert message.to == ["ada@example.com"]
    assert "/verify-email?token=" in message.body


def test_verification_email_carries_no_personal_or_health_data(api, commit):
    with commit():
        register(api)
    message = mail.outbox[0]
    text = message.subject + message.body
    assert PASSWORD not in text
    assert "Ada" not in text
    assert "ada@example.com" not in message.body  # the address is not put in the URL or text


def test_nothing_is_sent_until_the_transaction_commits(api):
    register(api)  # callbacks never run: the test transaction is not committed
    assert mail.outbox == []


def test_a_failed_registration_sends_nothing(api, commit):
    with commit():
        response = api.post(
            REGISTER,
            {"email": "a@example.com", "password": "short", "adult_attested": True},
            format="json",
        )
    assert response.status_code == 400
    assert mail.outbox == []


def test_email_failure_does_not_break_registration_and_is_logged_without_the_address(
    api, commit, caplog
):
    with mock.patch(
        "apps.identity.emails.send_mail", side_effect=OSError("refused ada@example.com")
    ):
        with caplog.at_level(logging.ERROR), commit():
            response = register(api)
    assert response.status_code == 201
    assert User.objects.filter(email="ada@example.com").exists()
    assert "Could not send verification email" in caplog.text
    assert "ada@example.com" not in caplog.text


# --- sign-in is gated -----------------------------------------------------------


def test_unverified_user_cannot_sign_in_and_is_told_why(api):
    register(api)
    response = sign_in(api)
    assert response.status_code == 401
    body = response.json()
    assert body["code"] == "email_not_verified"
    assert "access" not in body and "refresh" not in body


def test_refused_sign_in_does_not_record_a_login(api):
    register(api)
    sign_in(api)
    assert User.objects.get().last_login is None


def test_wrong_password_on_an_unverified_account_gives_the_generic_error(api):
    register(api)
    response = sign_in(api, password="wrong-password-123")
    assert response.status_code == 401
    assert response.json().get("code") != "email_not_verified"


def test_verified_user_signs_in(api):
    User.objects.create_user(
        email="ada@example.com", password=PASSWORD, email_verified_at=timezone.now()
    )
    assert sign_in(api).status_code == 200


# --- verifying ------------------------------------------------------------------


def test_verify_marks_the_email_verified_and_sign_in_then_works(api, commit):
    token = registered_with_token(api, commit)
    response = api.post(VERIFY, {"token": token}, format="json")
    assert response.status_code == 200
    assert User.objects.get().email_verified_at is not None
    assert sign_in(api).status_code == 200


def test_verify_is_public(api, commit):
    token = registered_with_token(api, commit)
    assert APIClient().post(VERIFY, {"token": token}, format="json").status_code == 200


def test_a_token_works_once(api, commit):
    token = registered_with_token(api, commit)
    assert api.post(VERIFY, {"token": token}, format="json").status_code == 200
    first_time = User.objects.get().email_verified_at
    assert api.post(VERIFY, {"token": token}, format="json").status_code == 400
    assert User.objects.get().email_verified_at == first_time


def test_expired_token_is_refused(api, commit):
    token = registered_with_token(api, commit)
    with mock.patch("time.time", return_value=timezone.now().timestamp() + 25 * 3600):
        response = api.post(VERIFY, {"token": token}, format="json")
    assert response.status_code == 400
    assert User.objects.get().email_verified_at is None


@pytest.mark.parametrize("token", ["", "garbage", "a:b:c", "x" * 600])
def test_bad_tokens_are_refused(api, token):
    register(api)
    assert api.post(VERIFY, {"token": token}, format="json").status_code == 400
    assert User.objects.get().email_verified_at is None


def test_token_signed_with_another_salt_is_refused(api):
    from django.core import signing

    register(api)
    user = User.objects.get()
    forged = signing.dumps({"u": str(user.pk)}, salt="something-else")
    assert api.post(VERIFY, {"token": forged}, format="json").status_code == 400


def test_token_for_a_deleted_or_inactive_user_is_refused(api, commit):
    token = registered_with_token(api, commit)
    User.objects.update(is_active=False)
    assert api.post(VERIFY, {"token": token}, format="json").status_code == 400
    User.objects.all().delete()
    assert api.post(VERIFY, {"token": token}, format="json").status_code == 400


def test_all_failures_look_the_same(api, commit):
    token = registered_with_token(api, commit)
    api.post(VERIFY, {"token": token}, format="json")  # now used
    used = api.post(VERIFY, {"token": token}, format="json").json()
    garbage = api.post(VERIFY, {"token": "garbage"}, format="json").json()
    assert used == garbage


def test_verify_requires_a_token(api):
    assert api.post(VERIFY, {}, format="json").status_code == 400


# --- resend ---------------------------------------------------------------------


def test_resend_sends_a_new_working_link_to_an_unverified_account(api, commit):
    register(api)
    with commit():
        response = api.post(RESEND, {"email": "ADA@example.com"}, format="json")
    assert response.status_code == 202
    assert len(mail.outbox) == 1
    token = token_from(mail.outbox[0])
    assert api.post(VERIFY, {"token": token}, format="json").status_code == 200


def test_resend_gives_the_same_answer_and_sends_nothing_for_other_cases(api, commit):
    register(api)
    unverified = api.post(RESEND, {"email": "ada@example.com"}, format="json")
    User.objects.update(email_verified_at=timezone.now())
    mail.outbox.clear()
    with commit():
        verified = api.post(RESEND, {"email": "ada@example.com"}, format="json")
        unknown = api.post(RESEND, {"email": "nobody@example.com"}, format="json")
    assert mail.outbox == []
    assert unverified.status_code == verified.status_code == unknown.status_code == 202
    assert unverified.json() == verified.json() == unknown.json()


def test_resend_skips_inactive_accounts(api, commit):
    register(api)
    User.objects.update(is_active=False)
    with commit():
        api.post(RESEND, {"email": "ada@example.com"}, format="json")
    assert mail.outbox == []


def test_resend_rejects_a_malformed_address(api):
    assert api.post(RESEND, {"email": "nope"}, format="json").status_code == 400


# --- duplicate registration -----------------------------------------------------


def test_duplicate_registration_returns_an_error_and_notifies_the_account_holder(api, commit):
    with commit():
        assert register(api).status_code == 201
    mail.outbox.clear()
    with commit():
        response = register(api, email="ADA@example.com")
    assert response.status_code == 400
    assert "email" in response.json()
    assert User.objects.count() == 1
    assert len(mail.outbox) == 1
    notice = mail.outbox[0]
    assert notice.to == ["ada@example.com"]
    assert "already" in notice.body
    # A notice, not a way in: no link, no token.
    assert "http" not in notice.body and "token" not in notice.body


def test_duplicate_notice_does_not_change_the_existing_account(api, commit):
    with commit():
        register(api)
    before = User.objects.values().get()
    with commit():
        register(api)
    assert User.objects.values().get() == before


# --- rate limiting --------------------------------------------------------------


@pytest.mark.parametrize("url,payload", [(VERIFY, {"token": "x"}), (RESEND, {"email": "a@b.co"})])
def test_verify_and_resend_are_rate_limited(api, url, payload):
    cache.clear()
    codes = [api.post(url, payload, format="json").status_code for _ in range(12)]
    assert 429 in codes[10:]


# --- service level --------------------------------------------------------------


def test_services_verify_email_returns_the_user(commit):
    with commit():
        user = services.register_user(email="a@example.com", password=PASSWORD, adult_attested=True)
    token = token_from(mail.outbox[0])
    assert services.verify_email(token).pk == user.pk
    with pytest.raises(services.InvalidVerificationToken):
        services.verify_email(token)
