"""Organizations, teams, memberships and invitations.

A membership records who belongs where and in which role. It grants no access to health
data. Consent grants (step 5) decide that.

There are two structures. A person's personal space is not stored here at all: it needs no
organization. An organization is the payer for its coaches and athletes (billing comes
later). Every team belongs to exactly one organization.
"""

import uuid

from django.conf import settings
from django.db import models
from django.db.models import F, Q
from django.db.models.functions import Lower
from django.utils import timezone


class Organization(models.Model):
    """A club, college or clinic. It outlives the coaches and athletes under it."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    name = models.CharField(max_length=200)
    created_at = models.DateTimeField(auto_now_add=True)

    def __str__(self):
        return str(self.id)


class Team(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    organization = models.ForeignKey(Organization, on_delete=models.PROTECT, related_name="teams")
    name = models.CharField(max_length=200)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                F("organization"), Lower("name"), name="organizations_team_name_unique_per_org"
            ),
        ]

    def __str__(self):
        return str(self.id)


class Role(models.TextChoices):
    # The organization admin. Not tied to a team.
    OWNER = "owner", "Owner"
    COACH = "coach", "Coach"
    ATHLETE = "athlete", "Athlete"


class MembershipStatus(models.TextChoices):
    ACTIVE = "active", "Active"
    ENDED = "ended", "Ended"


class Membership(models.Model):
    """One person in one role. A person can hold several, in one or many organizations."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    user = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="memberships"
    )
    organization = models.ForeignKey(
        Organization, on_delete=models.PROTECT, related_name="memberships"
    )
    # Required for coach and athlete, empty for owner (enforced below).
    team = models.ForeignKey(
        Team, null=True, blank=True, on_delete=models.PROTECT, related_name="memberships"
    )
    role = models.CharField(max_length=10, choices=Role.choices)
    status = models.CharField(
        max_length=10, choices=MembershipStatus.choices, default=MembershipStatus.ACTIVE
    )
    started_at = models.DateTimeField(default=timezone.now)
    ended_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        constraints = [
            # Owners belong to the organization, coaches and athletes to a team.
            models.CheckConstraint(
                condition=(
                    Q(role="owner", team__isnull=True)
                    | Q(role__in=["coach", "athlete"], team__isnull=False)
                ),
                name="organizations_membership_team_matches_role",
            ),
            models.CheckConstraint(
                condition=Q(status__in=["active", "ended"]),
                name="organizations_membership_status_valid",
            ),
            models.CheckConstraint(
                condition=Q(status="active", ended_at__isnull=True)
                | Q(status="ended", ended_at__isnull=False),
                name="organizations_membership_ended_matches_status",
            ),
            # No duplicate active seats.
            models.UniqueConstraint(
                fields=["user", "organization"],
                condition=Q(role="owner", status="active"),
                name="organizations_one_active_owner_seat",
            ),
            models.UniqueConstraint(
                fields=["user", "team", "role"],
                condition=Q(status="active", team__isnull=False),
                name="organizations_one_active_team_seat",
            ),
        ]
        indexes = [models.Index(fields=["user", "status"])]

    def __str__(self):
        return str(self.id)


class InvitationStatus(models.TextChoices):
    PENDING = "pending", "Pending"
    ACCEPTED = "accepted", "Accepted"
    REVOKED = "revoked", "Revoked"


class Invitation(models.Model):
    """An owner invites a coach, a coach invites an athlete. Accepting creates a membership."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    organization = models.ForeignKey(
        Organization, on_delete=models.PROTECT, related_name="invitations"
    )
    team = models.ForeignKey(Team, on_delete=models.PROTECT, related_name="invitations")
    role = models.CharField(
        max_length=10, choices=[(Role.COACH, "Coach"), (Role.ATHLETE, "Athlete")]
    )
    invited_email = models.EmailField(max_length=254)
    invited_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="invitations_sent"
    )
    # Only a hash of the token is stored. The token itself exists only in the email.
    token_hash = models.CharField(max_length=64, unique=True)
    status = models.CharField(
        max_length=10, choices=InvitationStatus.choices, default=InvitationStatus.PENDING
    )
    created_at = models.DateTimeField(auto_now_add=True)
    expires_at = models.DateTimeField()
    accepted_at = models.DateTimeField(null=True, blank=True)
    accepted_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="invitations_accepted",
    )

    class Meta:
        constraints = [
            models.CheckConstraint(
                condition=Q(invited_email=Lower("invited_email")),
                name="organizations_invitation_email_lowercase",
            ),
            models.CheckConstraint(
                condition=Q(role__in=["coach", "athlete"]),
                name="organizations_invitation_role_valid",
            ),
            # One open invitation per person, team and role.
            models.UniqueConstraint(
                fields=["team", "invited_email", "role"],
                condition=Q(status="pending"),
                name="organizations_one_pending_invitation",
            ),
        ]

    def __str__(self):
        return str(self.id)
