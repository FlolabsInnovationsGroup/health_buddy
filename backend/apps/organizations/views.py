from rest_framework import status
from rest_framework.response import Response
from rest_framework.views import APIView

from . import services
from .serializers import (
    AcceptSerializer,
    InvitationSerializer,
    InviteSerializer,
    MembershipSerializer,
    NameSerializer,
    OrganizationSerializer,
    RosterEntrySerializer,
    TeamSerializer,
)


def _not_found():
    return Response({"detail": "Not found."}, status=status.HTTP_404_NOT_FOUND)


def _forbidden():
    return Response(
        {"detail": "You do not have permission to do this."}, status=status.HTTP_403_FORBIDDEN
    )


class OrganizationListView(APIView):
    def get(self, request):
        """The organizations the signed-in person belongs to, with their seats."""
        memberships = services.list_my_memberships(request.user)
        return Response(MembershipSerializer(memberships, many=True).data)

    def post(self, request):
        serializer = NameSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        try:
            organization = services.create_organization(
                creator=request.user, name=serializer.validated_data["name"]
            )
        except services.PermissionDenied:
            return _forbidden()
        except services.InvalidName:
            return Response({"name": ["Enter a name."]}, status=status.HTTP_400_BAD_REQUEST)
        return Response(OrganizationSerializer(organization).data, status=status.HTTP_201_CREATED)


class TeamListView(APIView):
    def get(self, request, organization_id):
        try:
            teams = services.list_teams(actor=request.user, organization_id=organization_id)
        except services.NotFound:
            return _not_found()
        return Response(TeamSerializer(teams, many=True).data)

    def post(self, request, organization_id):
        serializer = NameSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        try:
            team = services.create_team(
                actor=request.user,
                organization_id=organization_id,
                name=serializer.validated_data["name"],
            )
        except services.NotFound:
            return _not_found()
        except services.PermissionDenied:
            return _forbidden()
        except services.InvalidName:
            return Response({"name": ["Enter a name."]}, status=status.HTTP_400_BAD_REQUEST)
        except services.NameTaken:
            return Response(
                {"name": ["A team with this name already exists."]},
                status=status.HTTP_400_BAD_REQUEST,
            )
        return Response(TeamSerializer(team).data, status=status.HTTP_201_CREATED)


class TeamMembersView(APIView):
    def get(self, request, team_id):
        try:
            members = services.list_team_members(actor=request.user, team_id=team_id)
        except services.NotFound:
            return _not_found()
        except services.PermissionDenied:
            return _forbidden()
        return Response(RosterEntrySerializer(members, many=True).data)


class TeamInvitationView(APIView):
    throttle_scope = "invitations"

    def post(self, request, team_id):
        serializer = InviteSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data
        try:
            invitation = services.invite(
                actor=request.user, team_id=team_id, email=data["email"], role=data["role"]
            )
        except services.NotFound:
            return _not_found()
        except services.PermissionDenied:
            return _forbidden()
        except services.AlreadyMember:
            return Response(
                {"email": ["This person already holds that role on this team."]},
                status=status.HTTP_409_CONFLICT,
            )
        return Response(InvitationSerializer(invitation).data, status=status.HTTP_201_CREATED)


class InvitationDetailView(APIView):
    def delete(self, request, invitation_id):
        try:
            services.revoke_invitation(actor=request.user, invitation_id=invitation_id)
        except services.NotFound:
            return _not_found()
        except services.PermissionDenied:
            return _forbidden()
        return Response(status=status.HTTP_204_NO_CONTENT)


class InvitationAcceptView(APIView):
    throttle_scope = "auth"

    def post(self, request):
        serializer = AcceptSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        try:
            membership = services.accept_invitation(
                user=request.user, token=serializer.validated_data["token"]
            )
        except services.InvalidInvitation:
            return Response(
                {"token": ["This invitation is invalid or has expired."]},
                status=status.HTTP_400_BAD_REQUEST,
            )
        return Response(MembershipSerializer(membership).data, status=status.HTTP_201_CREATED)


class MembershipDetailView(APIView):
    def delete(self, request, membership_id):
        try:
            services.end_membership(actor=request.user, membership_id=membership_id)
        except services.NotFound:
            return _not_found()
        except services.PermissionDenied:
            return _forbidden()
        except services.LastOwner:
            return Response(
                {"detail": "An organization must keep at least one active owner."},
                status=status.HTTP_409_CONFLICT,
            )
        return Response(status=status.HTTP_204_NO_CONTENT)
