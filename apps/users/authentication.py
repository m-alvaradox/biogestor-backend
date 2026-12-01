"""JWT authentication against the BioGestor User model."""

from rest_framework.exceptions import AuthenticationFailed
from rest_framework_simplejwt.authentication import JWTAuthentication
from rest_framework_simplejwt.exceptions import InvalidToken
from rest_framework_simplejwt.settings import api_settings

from .models import User


class BioGestorJWTAuthentication(JWTAuthentication):
    """Validate the token and load apps.users.User (not django.contrib.auth.User)."""

    def get_user(self, validated_token):
        try:
            user_id = validated_token[api_settings.USER_ID_CLAIM]
        except KeyError as error:
            raise InvalidToken("El token no contiene un identificador de usuario.") from error

        user = User.objects.select_related("role").filter(pk=user_id).first()
        if user is None:
            raise AuthenticationFailed("Usuario no encontrado.", code="user_not_found")
        if not user.is_active:
            raise AuthenticationFailed("El usuario está inactivo.", code="user_inactive")
        return user
