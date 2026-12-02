import pytest
from django.utils import timezone
from rest_framework.test import APIClient

from apps.identity.models import User
from apps.organizations import services

PASSWORD = "a-long-test-passphrase-42"


@pytest.fixture
def commit(django_capture_on_commit_callbacks):
    """Run on_commit callbacks, so emails are actually sent in tests."""
    return lambda: django_capture_on_commit_callbacks(execute=True)


def make_user(email, *, verified=True, adult=True, name=""):
    return User.objects.create_user(
        email=email,
        password=PASSWORD,
        display_name=name,
        email_verified_at=timezone.now() if verified else None,
        adult_attested_at=timezone.now() if adult else None,
    )


@pytest.fixture
def make():
    return make_user


def client_for(user):
    client = APIClient()
    client.force_authenticate(user=user)
    return client


@pytest.fixture
def as_user():
    return client_for


@pytest.fixture
def world(db):
    """An organization with one team, an owner, a coach and an athlete, all active."""
    owner = make_user("owner@example.com", name="Olu")
    coach = make_user("coach@example.com", name="Chidi")
    athlete = make_user("athlete@example.com", name="Ada")
    org = services.create_organization(creator=owner, name="University X")
    team = services.create_team(actor=owner, organization_id=org.pk, name="Track")
    from apps.organizations.models import Membership, Role

    coach_seat = Membership.objects.create(user=coach, organization=org, team=team, role=Role.COACH)
    athlete_seat = Membership.objects.create(
        user=athlete, organization=org, team=team, role=Role.ATHLETE
    )
    return {
        "owner": owner,
        "coach": coach,
        "athlete": athlete,
        "org": org,
        "team": team,
        "coach_seat": coach_seat,
        "athlete_seat": athlete_seat,
    }
