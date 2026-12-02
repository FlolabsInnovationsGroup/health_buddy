from django.urls import path

from . import views

urlpatterns = [
    path("organizations/", views.OrganizationListView.as_view(), name="organizations"),
    path(
        "organizations/<uuid:organization_id>/teams/",
        views.TeamListView.as_view(),
        name="organization-teams",
    ),
    path("teams/<uuid:team_id>/members/", views.TeamMembersView.as_view(), name="team-members"),
    path(
        "teams/<uuid:team_id>/invitations/",
        views.TeamInvitationView.as_view(),
        name="team-invitations",
    ),
    path("invitations/accept/", views.InvitationAcceptView.as_view(), name="invitation-accept"),
    path(
        "invitations/<uuid:invitation_id>/",
        views.InvitationDetailView.as_view(),
        name="invitation-detail",
    ),
    path(
        "memberships/<uuid:membership_id>/",
        views.MembershipDetailView.as_view(),
        name="membership-detail",
    ),
]
