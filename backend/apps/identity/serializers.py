from rest_framework import serializers
from rest_framework.exceptions import AuthenticationFailed
from rest_framework_simplejwt.serializers import TokenObtainPairSerializer

from .models import User


class RegisterSerializer(serializers.Serializer):
    email = serializers.EmailField(max_length=254)
    password = serializers.CharField(write_only=True, trim_whitespace=False, max_length=128)
    display_name = serializers.CharField(
        max_length=150, required=False, allow_blank=True, default=""
    )
    adult_attested = serializers.BooleanField()


class UserSerializer(serializers.ModelSerializer):
    # The subject id is deliberately not exposed. It stays on the server side.
    class Meta:
        model = User
        fields = ["id", "email", "display_name", "date_joined"]
        read_only_fields = fields


class VerifyEmailSerializer(serializers.Serializer):
    token = serializers.CharField(max_length=512)


class ResendVerificationSerializer(serializers.Serializer):
    email = serializers.EmailField(max_length=254)


class VerifiedTokenObtainPairSerializer(TokenObtainPairSerializer):
    """Sign-in works only after the email address is verified.

    This runs after the password has been checked and before any token is issued or
    last_login is recorded, so the specific message is shown only to someone who knows
    the password.
    """

    @classmethod
    def get_token(cls, user):
        if user.email_verified_at is None:
            raise AuthenticationFailed(
                {
                    "detail": "Verify your email address before signing in.",
                    "code": "email_not_verified",
                }
            )
        return super().get_token(user)
