"""Public interface of the organizations app. Other apps call these functions, not the models.

Permission rules live here, not in views:
- Anyone with a verified email, adult attested, can create an organization and becomes its owner.
- An owner creates teams and invites coaches. A coach invites athletes to their own team.
- Membership grants no access to health data. Consent (step 5) decides that.
- Someone who is not a member of an organization cannot tell it exists (NotFound).
"""

import hashlib
import secrets
import uuid
from datetime import timedelta

from django.conf import settings
from django.db import IntegrityError, transaction
from django.utils import timezone

from . import emails
from .models import (
    Invitation,
    InvitationStatus,
    Membership,
    MembershipStatus,
    Organization,
    Role,
    Team,
)


class NotFound(Exception):
    """The thing does not exist, or the actor may not know it exists."""


class PermissionDenied(Exception):
    """The actor can see this but may not do it."""


class InvalidInvitation(Exception):
    """Forged, expired, used, revoked, or meant for someone else. The caller is not told which."""


class AlreadyMember(Exception):
    """That person already holds this role on this team."""


class LastOwner(Exception):
    """An organization must always keep at least one active owner."""


class NameTaken(Exception):
    """A team with this name already exists in the organization."""


class InvalidName(Exception):
    """The name is empty or too long."""


# --- helpers ---------------------------------------------------------------------


def _active(**filters):
    return Membership.objects.filter(status=MembershipStatus.ACTIVE, **filters)


def _clean_name(name: str) -> str:
    name = " ".join((name or "").split())
    if not name or len(name) > 200:
        raise InvalidName
    return name


def _hash(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def _require_adult_and_verified(user) -> None:
    if user.email_verified_at is None or user.adult_attested_at is None:
        raise PermissionDenied


def _organization_for_member(actor, organization_id) -> Organization:
    """The organization, if the actor is an active member of it. NotFound otherwise."""
    try:
        organization = Organization.objects.get(pk=organization_id)
    except (Organization.DoesNotExist, ValueError, TypeError):
        raise NotFound from None
    if not _active(user=actor, organization=organization).exists():
        raise NotFound
    return organization


# --- questions other apps ask -----------------------------------------------------


def is_member(user, *, organization=None, team=None, role=None) -> bool:
    """True if the user holds an active membership matching every given filter."""
    filters = {}
    if organization is not None:
        filters["organization"] = organization
    if team is not None:
        filters["team"] = team
    if role is not None:
        filters["role"] = role
    return _active(user=user, **filters).exists()


def get_user_roles(user) -> list[dict]:
    """Every active seat the user holds, for choosing a dashboard."""
    rows = _active(user=user).values("organization_id", "team_id", "role")
    return list(rows)


def get_team_member_ids(team, role=None) -> list[uuid.UUID]:
    """User ids of active members of a team. Consent maps them to subjects, not this app."""
    filters = {"team": team}
    if role is not None:
        filters["role"] = role
    return list(_active(**filters).values_list("user_id", flat=True))


def list_my_memberships(user):
    return _active(user=user).select_related("organization", "team").order_by("started_at")


# --- organizations and teams ------------------------------------------------------


@transaction.atomic
def create_organization(*, creator, name: str) -> Organization:
    """Create an organization. The creator becomes its owner, and acts in its name."""
    _require_adult_and_verified(creator)
    organization = Organization.objects.create(name=_clean_name(name))
    Membership.objects.create(user=creator, organization=organization, role=Role.OWNER)
    return organization


@transaction.atomic
def create_team(*, actor, organization_id, name: str) -> Team:
    organization = _organization_for_member(actor, organization_id)
    if not _active(user=actor, organization=organization, role=Role.OWNER).exists():
        raise PermissionDenied
    try:
        with transaction.atomic():
            return Team.objects.create(organization=organization, name=_clean_name(name))
    except IntegrityError:
        raise NameTaken from None


def list_teams(*, actor, organization_id):
    """Owners see every team. Coaches and athletes see the teams they belong to."""
    organization = _organization_for_member(actor, organization_id)
    teams = Team.objects.filter(organization=organization).order_by("name")
    if _active(user=actor, organization=organization, role=Role.OWNER).exists():
        return teams
    return teams.filter(
        memberships__user=actor, memberships__status=MembershipStatus.ACTIVE
    ).distinct()


def list_team_members(*, actor, team_id):
    """The roster. Visible to the organization's owner and to the team's coaches."""
    team = _team_for_member(actor, team_id)
    if not _can_see_roster(actor, team):
        raise PermissionDenied
    return _active(team=team).select_related("user").order_by("role", "started_at")


def _team_for_member(actor, team_id) -> Team:
    try:
        team = Team.objects.select_related("organization").get(pk=team_id)
    except (Team.DoesNotExist, ValueError, TypeError):
        raise NotFound from None
    if not _active(user=actor, organization=team.organization).exists():
        raise NotFound
    return team


def _is_owner(actor, organization) -> bool:
    return _active(user=actor, organization=organization, role=Role.OWNER).exists()


def _is_coach_of(actor, team) -> bool:
    return _active(user=actor, team=team, role=Role.COACH).exists()


def _can_see_roster(actor, team) -> bool:
    return _is_owner(actor, team.organization) or _is_coach_of(actor, team)


# --- invitations ------------------------------------------------------------------


@transaction.atomic
def invite(*, actor, team_id, email: str, role: str) -> Invitation:
    """An owner invites a coach. A coach of the team invites an athlete."""
    if role not in (Role.COACH, Role.ATHLETE):
        raise PermissionDenied
    team = _team_for_member(actor, team_id)
    allowed = (
        _is_owner(actor, team.organization) if role == Role.COACH else _is_coach_of(actor, team)
    )
    if not allowed:
        raise PermissionDenied
    email = email.strip().lower()
    if _active(team=team, role=role, user__email=email).exists():
        raise AlreadyMember
    # A newer invitation replaces an older open one, so there is only ever one live link.
    Invitation.objects.filter(
        team=team, invited_email=email, role=role, status=InvitationStatus.PENDING
    ).update(status=InvitationStatus.REVOKED)
    token = secrets.token_urlsafe(32)
    invitation = Invitation.objects.create(
        organization=team.organization,
        team=team,
        role=role,
        invited_email=email,
        invited_by=actor,
        token_hash=_hash(token),
        expires_at=timezone.now() + timedelta(days=settings.INVITATION_DAYS),
    )
    emails.send_invitation_email(
        to=email,
        token=token,
        organization_name=team.organization.name,
        team_name=team.name,
        role=role,
    )
    return invitation


@transaction.atomic
def accept_invitation(*, user, token: str) -> Membership:
    """Accepting creates a membership and nothing else. It shares no health data.

    The person must be signed in with a verified, adult-attested account whose email is the
    one invited. Every failure raises InvalidInvitation, so the caller learns nothing more.
    """
    if user.email_verified_at is None or user.adult_attested_at is None:
        raise InvalidInvitation
    invitation = (
        Invitation.objects.select_for_update()
        .select_related("team")
        .filter(token_hash=_hash(token or ""), status=InvitationStatus.PENDING)
        .first()
    )
    if (
        invitation is None
        or invitation.expires_at <= timezone.now()
        or invitation.invited_email != user.email.strip().lower()
    ):
        raise InvalidInvitation
    membership = _active(user=user, team=invitation.team, role=invitation.role).first()
    if membership is None:
        membership = Membership.objects.create(
            user=user,
            organization=invitation.organization,
            team=invitation.team,
            role=invitation.role,
        )
    invitation.status = InvitationStatus.ACCEPTED
    invitation.accepted_at = timezone.now()
    invitation.accepted_by = user
    invitation.save(update_fields=["status", "accepted_at", "accepted_by"])
    return membership


@transaction.atomic
def revoke_invitation(*, actor, invitation_id) -> Invitation:
    """The owner, or the person who sent the invitation, can cancel it while it is open."""
    try:
        invitation = Invitation.objects.select_for_update().get(pk=invitation_id)
    except (Invitation.DoesNotExist, ValueError, TypeError):
        raise NotFound from None
    if not _active(user=actor, organization=invitation.organization).exists():
        raise NotFound
    if not (_is_owner(actor, invitation.organization) or invitation.invited_by_id == actor.pk):
        raise PermissionDenied
    if invitation.status != InvitationStatus.PENDING:
        raise NotFound
    invitation.status = InvitationStatus.REVOKED
    invitation.save(update_fields=["status"])
    return invitation


# --- ending a membership ----------------------------------------------------------


@transaction.atomic
def end_membership(*, actor, membership_id) -> Membership:
    """Leave, or remove someone.

    A person can end their own. An owner can end any in the organization. A coach can end
    an athlete on their own team. The last active owner can never be ended.
    """
    try:
        membership = Membership.objects.select_related("organization", "team").get(
            pk=membership_id, status=MembershipStatus.ACTIVE
        )
    except (Membership.DoesNotExist, ValueError, TypeError):
        raise NotFound from None
    organization = membership.organization
    own = membership.user_id == actor.pk
    if not own and not _active(user=actor, organization=organization).exists():
        raise NotFound
    allowed = (
        own
        or _is_owner(actor, organization)
        or (
            membership.role == Role.ATHLETE
            and membership.team is not None
            and _is_coach_of(actor, membership.team)
        )
    )
    if not allowed:
        raise PermissionDenied
    # Lock the organization so two owners cannot remove each other at the same moment.
    Organization.objects.select_for_update().get(pk=organization.pk)
    if membership.role == Role.OWNER:
        other_owners = _active(organization=organization, role=Role.OWNER).exclude(pk=membership.pk)
        if not other_owners.exists():
            raise LastOwner
    membership.status = MembershipStatus.ENDED
    membership.ended_at = timezone.now()
    membership.save(update_fields=["status", "ended_at"])
    return membership
