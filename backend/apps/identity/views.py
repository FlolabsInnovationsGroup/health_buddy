from django.core.exceptions import ValidationError as DjangoValidationError
from rest_framework import status
from rest_framework.permissions import AllowAny
from rest_framework.response import Response
from rest_framework.views import APIView
from rest_framework_simplejwt.views import (
    TokenBlacklistView,
    TokenObtainPairView,
    TokenRefreshView,
)

from . import services
from .serializers import (
    RegisterSerializer,
    ResendVerificationSerializer,
    UserSerializer,
    VerifiedTokenObtainPairSerializer,
    VerifyEmailSerializer,
)


class RegisterView(APIView):
    authentication_classes: list = []
    permission_classes = [AllowAny]
    throttle_scope = "auth"

    def post(self, request):
        serializer = RegisterSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data
        try:
            user = services.register_user(
                email=data["email"],
                password=data["password"],
                display_name=data["display_name"],
                adult_attested=data["adult_attested"],
            )
        except services.AdultAttestationRequired:
            return Response(
                {"adult_attested": ["You must confirm you are 18 or older to create an account."]},
                status=status.HTTP_400_BAD_REQUEST,
            )
        except services.EmailAlreadyRegistered:
            # The caller gets the error. The account holder gets an email about the attempt.
            services.notify_duplicate_registration(data["email"])
            return Response(
                {"email": ["An account with this email already exists."]},
                status=status.HTTP_400_BAD_REQUEST,
            )
        except DjangoValidationError as exc:
            return Response({"password": exc.messages}, status=status.HTTP_400_BAD_REQUEST)
        return Response(UserSerializer(user).data, status=status.HTTP_201_CREATED)


class VerifyEmailView(APIView):
    authentication_classes: list = []
    permission_classes = [AllowAny]
    throttle_scope = "auth"

    def post(self, request):
        serializer = VerifyEmailSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        try:
            services.verify_email(serializer.validated_data["token"])
        except services.InvalidVerificationToken:
            return Response(
                {"token": ["This verification link is invalid or has expired."]},
                status=status.HTTP_400_BAD_REQUEST,
            )
        return Response({"detail": "Email verified. You can now sign in."})


class ResendVerificationView(APIView):
    authentication_classes: list = []
    permission_classes = [AllowAny]
    throttle_scope = "auth"

    def post(self, request):
        serializer = ResendVerificationSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        services.resend_verification_email(serializer.validated_data["email"])
        # Same answer whether or not the address needs a link.
        return Response(
            {"detail": "If this address needs verification, a new link has been sent."},
            status=status.HTTP_202_ACCEPTED,
        )


class MeView(APIView):
    def get(self, request):
        return Response(UserSerializer(request.user).data)


class ThrottledTokenObtainPairView(TokenObtainPairView):
    throttle_scope = "auth"
    serializer_class = VerifiedTokenObtainPairSerializer


class ThrottledTokenRefreshView(TokenRefreshView):
    throttle_scope = "auth"


class ThrottledLogoutView(TokenBlacklistView):
    """Revokes a refresh token. Holding the token is the proof, so no access token is needed."""

    throttle_scope = "auth"
