import re
import uuid
from datetime import timedelta
from urllib.parse import parse_qs, urlparse

import pytest
from django.core import mail
from django.db import IntegrityError, transaction
from django.utils import timezone

from apps.identity.models import User
from apps.organizations import services
from apps.organizations.models import (
    Invitation,
    InvitationStatus,
    Membership,
    MembershipStatus,
    Organization,
    Role,
    Team,
)

pytestmark = pytest.mark.django_db

ORGS = "/api/v1/organizations/"


def teams_url(org):
    return f"/api/v1/organizations/{org.pk}/teams/"


def members_url(team):
    return f"/api/v1/teams/{team.pk}/members/"


def invite_url(team):
    return f"/api/v1/teams/{team.pk}/invitations/"


ACCEPT = "/api/v1/invitations/accept/"


def token_from(message) -> str:
    link = re.search(r"https?://\S+", message.body).group(0)
    return parse_qs(urlparse(link).query)["token"][0]


# --- creating an organization -----------------------------------------------------


def test_verified_adult_creates_an_organization_and_becomes_its_owner(make, as_user):
    ada = make("ada@example.com")
    response = as_user(ada).post(ORGS, {"name": "  University   X "}, format="json")
    assert response.status_code == 201
    assert response.json()["name"] == "University X"
    seat = Membership.objects.get()
    assert (seat.user, seat.role, seat.team, seat.status) == (ada, Role.OWNER, None, "active")


@pytest.mark.parametrize("kwargs", [{"verified": False}, {"adult": False}])
def test_unverified_or_unattested_user_cannot_create_an_organization(make, as_user, kwargs):
    user = make("x@example.com", **kwargs)
    assert as_user(user).post(ORGS, {"name": "Club"}, format="json").status_code == 403
    assert not Organization.objects.exists()


@pytest.mark.parametrize("name", ["", "   ", "x" * 201])
def test_organization_name_is_validated(make, as_user, name):
    assert (
        as_user(make("a@example.com")).post(ORGS, {"name": name}, format="json").status_code == 400
    )


def test_my_organizations_lists_only_my_seats(world, make, as_user):
    stranger = make("stranger@example.com")
    assert as_user(stranger).get(ORGS).json() == []
    seats = as_user(world["coach"]).get(ORGS).json()
    assert [(s["role"], s["team"]["name"]) for s in seats] == [("coach", "Track")]


def test_personal_space_needs_no_organization(make, as_user):
    solo = make("solo@example.com")
    assert services.get_user_roles(solo) == []
    assert as_user(solo).get(ORGS).json() == []


def test_one_person_can_hold_a_coach_seat_and_an_athlete_seat_elsewhere(world, make):
    other_owner = make("other@example.com")
    other_org = services.create_organization(creator=other_owner, name="Club Y")
    other_team = services.create_team(actor=other_owner, organization_id=other_org.pk, name="Swim")
    Membership.objects.create(
        user=world["coach"], organization=other_org, team=other_team, role=Role.ATHLETE
    )
    roles = {(r["role"]) for r in services.get_user_roles(world["coach"])}
    assert roles == {"coach", "athlete"}


# --- unauthenticated and hidden ----------------------------------------------------


@pytest.mark.parametrize(
    "method,path",
    [
        ("get", ORGS),
        ("post", ORGS),
        ("get", f"/api/v1/organizations/{uuid.uuid4()}/teams/"),
        ("get", f"/api/v1/teams/{uuid.uuid4()}/members/"),
        ("post", f"/api/v1/teams/{uuid.uuid4()}/invitations/"),
        ("post", ACCEPT),
        ("delete", f"/api/v1/invitations/{uuid.uuid4()}/"),
        ("delete", f"/api/v1/memberships/{uuid.uuid4()}/"),
    ],
)
def test_every_endpoint_requires_sign_in(method, path):
    from rest_framework.test import APIClient

    assert getattr(APIClient(), method)(path, {}, format="json").status_code == 401


def test_non_members_get_the_same_404_as_for_things_that_do_not_exist(world, make, as_user):
    stranger = as_user(make("stranger@example.com"))
    real = stranger.get(teams_url(world["org"]))
    fake = stranger.get(f"/api/v1/organizations/{uuid.uuid4()}/teams/")
    assert real.status_code == fake.status_code == 404
    assert real.json() == fake.json()
    assert stranger.get(members_url(world["team"])).status_code == 404
    assert (
        stranger.post(
            invite_url(world["team"]), {"email": "a@b.co", "role": "athlete"}, format="json"
        ).status_code
        == 404
    )
    assert (
        stranger.post(teams_url(world["org"]), {"name": "Mine"}, format="json").status_code == 404
    )


# --- teams -------------------------------------------------------------------------


def test_only_the_owner_creates_teams(world, as_user):
    ok = as_user(world["owner"]).post(teams_url(world["org"]), {"name": "Sprints"}, format="json")
    assert ok.status_code == 201
    for who in ("coach", "athlete"):
        denied = as_user(world[who]).post(teams_url(world["org"]), {"name": "Nope"}, format="json")
        assert denied.status_code == 403
    assert Team.objects.count() == 2


def test_team_names_are_unique_per_organization_ignoring_case(world, as_user, make):
    api = as_user(world["owner"])
    assert api.post(teams_url(world["org"]), {"name": "track"}, format="json").status_code == 400
    # Another organization may reuse the name.
    other = make("other@example.com")
    other_org = services.create_organization(creator=other, name="Club Y")
    assert (
        as_user(other).post(teams_url(other_org), {"name": "Track"}, format="json").status_code
        == 201
    )


def test_owner_sees_all_teams_and_others_see_only_theirs(world, as_user):
    services.create_team(actor=world["owner"], organization_id=world["org"].pk, name="Swim")
    owner_names = [t["name"] for t in as_user(world["owner"]).get(teams_url(world["org"])).json()]
    coach_names = [t["name"] for t in as_user(world["coach"]).get(teams_url(world["org"])).json()]
    assert owner_names == ["Swim", "Track"]
    assert coach_names == ["Track"]


def test_a_person_with_two_seats_on_one_team_sees_it_once(world, as_user):
    Membership.objects.create(
        user=world["coach"], organization=world["org"], team=world["team"], role=Role.ATHLETE
    )
    assert len(as_user(world["coach"]).get(teams_url(world["org"])).json()) == 1


# --- roster -----------------------------------------------------------------------


def test_owner_and_team_coach_see_the_roster_but_an_athlete_does_not(world, as_user):
    for who in ("owner", "coach"):
        response = as_user(world[who]).get(members_url(world["team"]))
        assert response.status_code == 200
        assert {m["role"] for m in response.json()} == {"coach", "athlete"}
    assert as_user(world["athlete"]).get(members_url(world["team"])).status_code == 403


def test_roster_shows_names_and_emails_but_no_user_ids(world, as_user):
    entry = as_user(world["owner"]).get(members_url(world["team"])).json()[0]
    assert set(entry) == {"id", "role", "display_name", "email", "started_at"}


def test_a_coach_of_another_team_cannot_see_this_roster(world, as_user, make):
    other_team = services.create_team(
        actor=world["owner"], organization_id=world["org"].pk, name="Swim"
    )
    rival = make("rival@example.com")
    Membership.objects.create(
        user=rival, organization=world["org"], team=other_team, role=Role.COACH
    )
    assert as_user(rival).get(members_url(world["team"])).status_code == 403


# --- inviting ---------------------------------------------------------------------


def test_owner_invites_a_coach_and_the_email_has_a_working_link(world, as_user, commit):
    with commit():
        response = as_user(world["owner"]).post(
            invite_url(world["team"]), {"email": "New@Example.com", "role": "coach"}, format="json"
        )
    assert response.status_code == 201
    body = response.json()
    assert body["invited_email"] == "new@example.com" and body["status"] == "pending"
    assert "token" not in body and "token_hash" not in body
    assert len(mail.outbox) == 1 and mail.outbox[0].to == ["new@example.com"]
    assert (
        "University X" in mail.outbox[0].body and "/accept-invitation?token=" in mail.outbox[0].body
    )


def test_the_token_is_stored_only_as_a_hash(world, as_user, commit):
    with commit():
        as_user(world["owner"]).post(
            invite_url(world["team"]), {"email": "new@example.com", "role": "coach"}, format="json"
        )
    token = token_from(mail.outbox[0])
    stored = Invitation.objects.get().token_hash
    assert token not in stored and len(stored) == 64


def test_the_invitation_email_carries_no_health_data(world, as_user, commit):
    with commit():
        as_user(world["coach"]).post(
            invite_url(world["team"]),
            {"email": "new@example.com", "role": "athlete"},
            format="json",
        )
    body = mail.outbox[0].body
    assert "does not share any of your health data" in body


def test_who_may_invite_whom(world, as_user):
    def post(who, role):
        return (
            as_user(world[who])
            .post(
                invite_url(world["team"]),
                {"email": f"{who}-{role}@example.com", "role": role},
                format="json",
            )
            .status_code
        )

    assert post("owner", "coach") == 201
    assert post("coach", "athlete") == 201
    assert post("coach", "coach") == 403  # only an owner invites coaches
    assert post("athlete", "athlete") == 403
    assert post("athlete", "coach") == 403
    assert (
        post("owner", "athlete") == 403
    )  # an owner who is not this team's coach does not invite athletes


def test_owner_cannot_invite_an_owner_through_this_endpoint(world, as_user):
    response = as_user(world["owner"]).post(
        invite_url(world["team"]), {"email": "x@example.com", "role": "owner"}, format="json"
    )
    assert response.status_code == 400
    assert not Invitation.objects.exists()


def test_a_coach_cannot_invite_athletes_to_another_team(world, as_user):
    other = services.create_team(actor=world["owner"], organization_id=world["org"].pk, name="Swim")
    response = as_user(world["coach"]).post(
        invite_url(other), {"email": "x@example.com", "role": "athlete"}, format="json"
    )
    assert response.status_code == 403


def test_an_owner_who_is_also_a_coach_can_invite_athletes(world, as_user, commit):
    # The admin invites their own address as a coach, accepts, and can then invite athletes.
    owner = world["owner"]
    with commit():
        as_user(owner).post(
            invite_url(world["team"]), {"email": owner.email, "role": "coach"}, format="json"
        )
    assert (
        as_user(owner)
        .post(ACCEPT, {"token": token_from(mail.outbox[0])}, format="json")
        .status_code
        == 201
    )
    response = as_user(owner).post(
        invite_url(world["team"]), {"email": "kid@example.com", "role": "athlete"}, format="json"
    )
    assert response.status_code == 201
    assert services.is_member(owner, team=world["team"], role=Role.COACH)
    assert services.is_member(owner, organization=world["org"], role=Role.OWNER)


def test_inviting_someone_already_on_the_team_in_that_role_is_a_conflict(world, as_user):
    response = as_user(world["coach"]).post(
        invite_url(world["team"]),
        {"email": "athlete@example.com", "role": "athlete"},
        format="json",
    )
    assert response.status_code == 409


def test_a_new_invitation_replaces_the_old_link(world, as_user, commit):
    api = as_user(world["owner"])
    payload = {"email": "new@example.com", "role": "coach"}
    with commit():
        api.post(invite_url(world["team"]), payload, format="json")
        api.post(invite_url(world["team"]), payload, format="json")
    old, new = (token_from(m) for m in mail.outbox)
    assert Invitation.objects.filter(status=InvitationStatus.PENDING).count() == 1
    newcomer = User.objects.create_user(
        email="new@example.com",
        password="x" * 14,
        email_verified_at=timezone.now(),
        adult_attested_at=timezone.now(),
    )
    with pytest.raises(services.InvalidInvitation):
        services.accept_invitation(user=newcomer, token=old)
    assert services.accept_invitation(user=newcomer, token=new).role == Role.COACH


def test_invitations_are_rate_limited(world, as_user):
    api = as_user(world["owner"])
    codes = [
        api.post(
            invite_url(world["team"]),
            {"email": f"p{i}@example.com", "role": "coach"},
            format="json",
        ).status_code
        for i in range(32)
    ]
    assert codes[:30] == [201] * 30
    assert 429 in codes[30:]


# --- accepting --------------------------------------------------------------------


def invited(world, as_user, commit, email="new@example.com", role="coach", by="owner"):
    with commit():
        as_user(world[by]).post(
            invite_url(world["team"]), {"email": email, "role": role}, format="json"
        )
    return token_from(mail.outbox[-1])


def test_accepting_creates_one_membership_and_nothing_else(world, make, as_user, commit):
    token = invited(world, as_user, commit)
    newcomer = make("new@example.com")
    before = Membership.objects.count()
    response = as_user(newcomer).post(ACCEPT, {"token": token}, format="json")
    assert response.status_code == 201
    assert Membership.objects.count() == before + 1
    seat = Membership.objects.get(user=newcomer)
    assert (seat.role, seat.team, seat.organization) == (Role.COACH, world["team"], world["org"])
    assert Invitation.objects.get().status == InvitationStatus.ACCEPTED


def test_a_token_works_once(world, make, as_user, commit):
    token = invited(world, as_user, commit)
    api = as_user(make("new@example.com"))
    assert api.post(ACCEPT, {"token": token}, format="json").status_code == 201
    assert api.post(ACCEPT, {"token": token}, format="json").status_code == 400
    assert Membership.objects.filter(user__email="new@example.com").count() == 1


def test_only_the_invited_address_can_accept(world, make, as_user, commit):
    token = invited(world, as_user, commit)
    thief = make("thief@example.com")
    assert as_user(thief).post(ACCEPT, {"token": token}, format="json").status_code == 400
    assert not Membership.objects.filter(user=thief).exists()
    assert Invitation.objects.get().status == InvitationStatus.PENDING


@pytest.mark.parametrize("kwargs", [{"verified": False}, {"adult": False}])
def test_unverified_or_unattested_person_cannot_accept(world, make, as_user, commit, kwargs):
    token = invited(world, as_user, commit)
    person = make("new@example.com", **kwargs)
    assert as_user(person).post(ACCEPT, {"token": token}, format="json").status_code == 400


def test_expired_revoked_and_garbage_tokens_all_look_the_same(world, make, as_user, commit):
    api = as_user(make("new@example.com"))
    token = invited(world, as_user, commit)
    Invitation.objects.update(expires_at=timezone.now())
    expired = api.post(ACCEPT, {"token": token}, format="json")
    Invitation.objects.update(
        expires_at=timezone.now() + timedelta(days=1), status=InvitationStatus.REVOKED
    )
    revoked = api.post(ACCEPT, {"token": token}, format="json")
    garbage = api.post(ACCEPT, {"token": "nope"}, format="json")
    assert expired.status_code == revoked.status_code == garbage.status_code == 400
    assert expired.json() == revoked.json() == garbage.json()


def test_athlete_joins_via_a_coach_invitation(world, make, as_user, commit):
    token = invited(world, as_user, commit, email="kid@example.com", role="athlete", by="coach")
    kid = make("kid@example.com")
    assert as_user(kid).post(ACCEPT, {"token": token}, format="json").status_code == 201
    assert services.is_member(kid, team=world["team"], role=Role.ATHLETE)
    assert not services.is_member(kid, role=Role.COACH)


def test_registering_with_an_organization_name_grants_nothing(world, make):
    # Membership exists only through an accepted invitation.
    assert not services.is_member(make("walkin@example.com"), organization=world["org"])


# --- revoking ---------------------------------------------------------------------


def test_owner_or_sender_can_revoke_but_another_coach_cannot(world, as_user, make, commit):
    second = make("coach2@example.com")
    Membership.objects.create(
        user=second, organization=world["org"], team=world["team"], role=Role.COACH
    )
    with commit():
        as_user(world["coach"]).post(
            invite_url(world["team"]), {"email": "a@example.com", "role": "athlete"}, format="json"
        )
    inv = Invitation.objects.get()
    url = f"/api/v1/invitations/{inv.pk}/"
    assert as_user(second).delete(url).status_code == 403
    assert as_user(make("stranger@example.com")).delete(url).status_code == 404
    assert as_user(world["coach"]).delete(url).status_code == 204
    inv.refresh_from_db()
    assert inv.status == InvitationStatus.REVOKED
    assert as_user(world["owner"]).delete(url).status_code == 404  # no longer open


# --- ending memberships -----------------------------------------------------------


def end(api, seat):
    return api.delete(f"/api/v1/memberships/{seat.pk}/")


def test_a_person_can_leave(world, as_user):
    assert end(as_user(world["athlete"]), world["athlete_seat"]).status_code == 204
    world["athlete_seat"].refresh_from_db()
    assert world["athlete_seat"].status == MembershipStatus.ENDED
    assert world["athlete_seat"].ended_at is not None
    assert not services.is_member(world["athlete"], team=world["team"])


def test_owner_removes_a_coach_and_coach_removes_an_athlete(world, as_user):
    assert end(as_user(world["coach"]), world["athlete_seat"]).status_code == 204
    assert end(as_user(world["owner"]), world["coach_seat"]).status_code == 204


def test_athletes_and_other_coaches_cannot_remove_people(world, as_user, make):
    other = make("a2@example.com")
    Membership.objects.create(
        user=other, organization=world["org"], team=world["team"], role=Role.ATHLETE
    )
    assert end(as_user(other), world["athlete_seat"]).status_code == 403
    assert end(as_user(world["athlete"]), world["coach_seat"]).status_code == 403
    assert end(as_user(world["coach"]), Membership.objects.get(role=Role.OWNER)).status_code == 403
    assert end(as_user(make("stranger@example.com")), world["athlete_seat"]).status_code == 404


def test_the_last_owner_cannot_leave_but_can_once_there_is_another(world, as_user, make):
    owner_seat = Membership.objects.get(role=Role.OWNER)
    assert end(as_user(world["owner"]), owner_seat).status_code == 409
    second = make("owner2@example.com")
    Membership.objects.create(user=second, organization=world["org"], role=Role.OWNER)
    assert end(as_user(world["owner"]), owner_seat).status_code == 204
    # Now the second one is the last.
    last = Membership.objects.get(user=second)
    assert end(as_user(second), last).status_code == 409


# --- questions other apps ask ----------------------------------------------------------


def test_service_questions(world):
    assert services.is_member(world["coach"], team=world["team"], role=Role.COACH)
    assert not services.is_member(world["athlete"], team=world["team"], role=Role.COACH)
    assert set(services.get_team_member_ids(world["team"])) == {
        world["coach"].pk,
        world["athlete"].pk,
    }
    assert services.get_team_member_ids(world["team"], role=Role.ATHLETE) == [world["athlete"].pk]


# --- database rules ---------------------------------------------------------------------


def test_database_rejects_an_owner_with_a_team_and_a_coach_without_one(world, make):
    user = make("z@example.com")
    for role, team in ((Role.OWNER, world["team"]), (Role.COACH, None)):
        with pytest.raises(IntegrityError), transaction.atomic():
            Membership.objects.create(user=user, organization=world["org"], team=team, role=role)


def test_database_rejects_duplicate_active_seats_and_inconsistent_end(world):
    with pytest.raises(IntegrityError), transaction.atomic():
        Membership.objects.create(
            user=world["coach"], organization=world["org"], team=world["team"], role=Role.COACH
        )
    with pytest.raises(IntegrityError), transaction.atomic():
        Membership.objects.filter(pk=world["coach_seat"].pk).update(status="ended")
    with pytest.raises(IntegrityError), transaction.atomic():
        Membership.objects.create(user=world["owner"], organization=world["org"], role=Role.OWNER)


def test_an_ended_seat_can_be_taken_again(world, as_user):
    end(as_user(world["athlete"]), world["athlete_seat"])
    again = Membership.objects.create(
        user=world["athlete"], organization=world["org"], team=world["team"], role=Role.ATHLETE
    )
    assert again.status == "active"
