from rest_framework import serializers

from .models import Invitation, Membership, Organization, Role, Team


class NameSerializer(serializers.Serializer):
    name = serializers.CharField(max_length=200)


class InviteSerializer(serializers.Serializer):
    email = serializers.EmailField(max_length=254)
    role = serializers.ChoiceField(choices=[Role.COACH.value, Role.ATHLETE.value])


class AcceptSerializer(serializers.Serializer):
    token = serializers.CharField(max_length=256)


class OrganizationSerializer(serializers.ModelSerializer):
    class Meta:
        model = Organization
        fields = ["id", "name", "created_at"]
        read_only_fields = fields


class TeamSerializer(serializers.ModelSerializer):
    organization_id = serializers.UUIDField(read_only=True)

    class Meta:
        model = Team
        fields = ["id", "organization_id", "name", "created_at"]
        read_only_fields = fields


class MembershipSerializer(serializers.ModelSerializer):
    organization = OrganizationSerializer(read_only=True)
    team = TeamSerializer(read_only=True)

    class Meta:
        model = Membership
        fields = ["id", "organization", "team", "role", "started_at"]
        read_only_fields = fields


class RosterEntrySerializer(serializers.ModelSerializer):
    display_name = serializers.CharField(source="user.display_name", read_only=True)
    email = serializers.EmailField(source="user.email", read_only=True)

    class Meta:
        model = Membership
        fields = ["id", "role", "display_name", "email", "started_at"]
        read_only_fields = fields


class InvitationSerializer(serializers.ModelSerializer):
    """Never includes the token. It exists only in the email."""

    team_id = serializers.UUIDField(read_only=True)
    organization_id = serializers.UUIDField(read_only=True)

    class Meta:
        model = Invitation
        fields = [
            "id",
            "organization_id",
            "team_id",
            "role",
            "invited_email",
            "status",
            "created_at",
            "expires_at",
        ]
        read_only_fields = fields
