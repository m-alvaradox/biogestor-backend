"""Authentication endpoints: /api/v1/auth/csrf|login|refresh|logout|me/."""

from django.conf import settings
from django.contrib.auth import get_user_model
from django.contrib.auth.models import update_last_login
from django.core.exceptions import ObjectDoesNotExist
from django.db import transaction
from django.middleware.csrf import get_token
from django.utils.decorators import method_decorator
from django.views.decorators.csrf import ensure_csrf_cookie
from drf_spectacular.utils import OpenApiParameter, OpenApiTypes, extend_schema, inline_serializer
from rest_framework import serializers, status
from rest_framework.exceptions import AuthenticationFailed
from rest_framework.permissions import AllowAny, IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView
from rest_framework_simplejwt.exceptions import TokenError
from rest_framework_simplejwt.serializers import TokenRefreshSerializer
from rest_framework_simplejwt.settings import api_settings
from rest_framework_simplejwt.tokens import RefreshToken

from apps.core.schema import DetailErrorSerializer

from .authentication import (
    delete_refresh_cookie,
    enforce_csrf,
    get_profile,
    set_refresh_cookie,
    user_can_authenticate,
)
from .models import User
from .serializers import CurrentUserSerializer, LoginSerializer
from .throttles import LoginRateThrottle

INVALID_CREDENTIALS = "Usuario o contraseña incorrectos."
INVALID_SESSION = "La sesión no es válida o expiró. Inicia sesión de nuevo."

CSRF_HEADER = OpenApiParameter(
    "X-XSRF-TOKEN",
    str,
    OpenApiParameter.HEADER,
    required=True,
    description="Valor csrf_token obtenido en auth/csrf/ con la cookie del mismo navegador.",
)
REFRESH_COOKIE_RESPONSE = OpenApiParameter(
    "Set-Cookie",
    str,
    OpenApiParameter.HEADER,
    response=[200],
    description="Cookie HttpOnly biogestor_refresh, limitada a /api/v1/auth/.",
)


class PublicAuthView(APIView):
    """Base for the auth endpoints that are called before having an access token."""

    authentication_classes = []
    permission_classes = [AllowAny]

    def get_authenticate_header(self, request):
        # Without authentication classes DRF would turn 401 into 403.
        return 'Bearer realm="api"'


class CsrfView(PublicAuthView):
    """Sets the CSRF cookie the frontend must echo back in a header."""

    @extend_schema(
        tags=["Autenticación"],
        summary="Obtener la cookie y el token CSRF",
        responses=inline_serializer("CsrfToken", {"csrf_token": serializers.CharField()}),
        parameters=[
            OpenApiParameter(
                "Set-Cookie",
                str,
                OpenApiParameter.HEADER,
                response=[200],
                description="Cookie XSRF-TOKEN requerida en login, refresh y logout.",
            )
        ],
    )
    @method_decorator(ensure_csrf_cookie)
    def get(self, request):
        return Response({"csrf_token": get_token(request)})


class LoginView(PublicAuthView):
    throttle_classes = [LoginRateThrottle]

    @extend_schema(
        tags=["Autenticación"],
        summary="Iniciar sesión",
        description="Envía primero una solicitud a auth/csrf/. Usa el campo access en Authorize.",
        parameters=[CSRF_HEADER, REFRESH_COOKIE_RESPONSE],
        request=LoginSerializer,
        responses={
            200: inline_serializer(
                "LoginResult",
                {"access": serializers.CharField(), "user": CurrentUserSerializer()},
            ),
            400: OpenApiTypes.OBJECT,
            401: DetailErrorSerializer,
            403: DetailErrorSerializer,
            429: DetailErrorSerializer,
        },
    )
    @transaction.atomic
    def post(self, request):
        enforce_csrf(request)
        serializer = LoginSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)

        username = serializer.validated_data["username"]
        password = serializer.validated_data["password"]

        try:
            # Account administration locks the same row before revoking sessions.
            profile = (
                User.objects.select_related("account")
                .select_for_update(of=("account",))
                .get(account__username__iexact=username)
            )
        except (User.DoesNotExist, User.MultipleObjectsReturned):
            profile = None

        account = profile.account if profile else None

        # Perform password hashing even when no account matches,
        # reducing timing differences between invalid login attempts.
        if account is None:
            get_user_model()().set_password(password)
            raise AuthenticationFailed(
                INVALID_CREDENTIALS,
                code="invalid_credentials",
            )

        if not account.check_password(password) or not user_can_authenticate(account):
            raise AuthenticationFailed(
                INVALID_CREDENTIALS,
                code="invalid_credentials",
            )

        refresh = RefreshToken.for_user(account)
        update_last_login(None, account)

        response = Response(
            {
                "access": str(refresh.access_token),
                "user": CurrentUserSerializer(profile).data,
            }
        )
        set_refresh_cookie(response, str(refresh))
        return response


class RefreshView(PublicAuthView):
    """Issues a new access token from the refresh cookie and rotates the cookie."""

    @extend_schema(
        tags=["Autenticación"],
        summary="Renovar el JWT de acceso",
        description="Requiere la cookie biogestor_refresh. El navegador la envía automáticamente.",
        parameters=[CSRF_HEADER, REFRESH_COOKIE_RESPONSE],
        request=None,
        responses={
            200: inline_serializer("AccessToken", {"access": serializers.CharField()}),
            401: DetailErrorSerializer,
            403: DetailErrorSerializer,
        },
    )
    def post(self, request):
        enforce_csrf(request)
        refresh = request.COOKIES.get(settings.AUTH_REFRESH_COOKIE_NAME)
        if not refresh:
            raise AuthenticationFailed(INVALID_SESSION, code="refresh_missing")

        serializer = TokenRefreshSerializer(data={"refresh": refresh})
        try:
            with transaction.atomic():
                token = RefreshToken(refresh)
                account_id = token.payload.get(api_settings.USER_ID_CLAIM)
                get_user_model().objects.select_for_update().get(
                    **{api_settings.USER_ID_FIELD: account_id}
                )
                # Recheck the blacklist and account state after acquiring the lock.
                serializer.is_valid(raise_exception=True)
        except (TokenError, ObjectDoesNotExist):
            # Expired, malformed or blacklisted token, or the account was deleted.
            response = Response({"detail": INVALID_SESSION}, status=status.HTTP_401_UNAUTHORIZED)
            delete_refresh_cookie(response)
            return response

        response = Response({"access": serializer.validated_data["access"]})
        set_refresh_cookie(response, serializer.validated_data["refresh"])
        return response


class LogoutView(PublicAuthView):
    """Blacklists the refresh token and removes its cookie.

    The access token is not revoked; it expires on its own (short lifetime).
    """

    @extend_schema(
        tags=["Autenticación"],
        summary="Cerrar sesión",
        description="Revoca el refresh de la cookie. El JWT de acceso conserva su vencimiento.",
        parameters=[CSRF_HEADER],
        request=None,
        responses={204: None, 403: DetailErrorSerializer},
    )
    def post(self, request):
        enforce_csrf(request)
        refresh = request.COOKIES.get(settings.AUTH_REFRESH_COOKIE_NAME)
        if refresh:
            try:
                RefreshToken(refresh).blacklist()
            except TokenError:
                pass  # Already invalid: nothing to revoke.

        response = Response(status=status.HTTP_204_NO_CONTENT)
        delete_refresh_cookie(response)
        return response


class CurrentUserView(APIView):
    permission_classes = [IsAuthenticated]

    @extend_schema(
        tags=["Autenticación"],
        summary="Consultar el perfil del usuario autenticado",
        responses={200: CurrentUserSerializer, 401: DetailErrorSerializer},
    )
    def get(self, request):
        return Response(CurrentUserSerializer(get_profile(request.user)).data)
