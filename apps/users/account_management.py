"""Transactional account administration for BioGestor profiles."""

import logging
from functools import partial

from django.contrib.auth import get_user_model
from django.contrib.auth.password_validation import validate_password
from django.core.exceptions import ValidationError as DjangoValidationError
from django.db import connection, transaction
from django.shortcuts import get_object_or_404
from django.utils.timezone import now
from rest_framework.exceptions import (
    APIException,
    NotAuthenticated,
    PermissionDenied,
    ValidationError,
)
from rest_framework_simplejwt.token_blacklist.models import BlacklistedToken, OutstandingToken

from apps.audit.service import record_event
from apps.catalogs.models import CatalogEntry

from .authentication import get_profile, user_can_authenticate
from .models import Role, User
from .permissions import ADMINISTRATOR_ONLY_MESSAGE, INACTIVE_PROFILE_MESSAGE

logger = logging.getLogger(__name__)
_ACCOUNT_MANAGEMENT_LOCK = int.from_bytes(b"BIOUSR", "big")


class AccountConflict(APIException):
    status_code = 409
    default_code = "account_conflict"


def _lock_account_management(actor):
    """Serialize account mutations and check the administrator again after acquiring the lock."""
    with connection.cursor() as cursor:
        cursor.execute("SELECT pg_advisory_xact_lock(%s)", [_ACCOUNT_MANAGEMENT_LOCK])

    current_actor = get_user_model().objects.filter(pk=actor.pk).first()
    if not user_can_authenticate(current_actor):
        raise NotAuthenticated(INACTIVE_PROFILE_MESSAGE)
    if not current_actor.is_superuser:
        raise PermissionDenied(ADMINISTRATOR_ONLY_MESSAGE)


def _audit(actor, profile, action):
    record_event(actor=get_profile(actor), action=action, resource=profile)
    transaction.on_commit(
        partial(
            logger.info,
            "account_management action=%s actor_id=%s profile_id=%s",
            action,
            actor.pk,
            profile.pk,
        ),
        robust=True,
    )


def _set_username(account, username):
    account_model = get_user_model()
    username = account_model.normalize_username(username)
    if account.pk is not None and account.username == username:
        return

    try:
        account_model._meta.get_field("username").clean(username, account)
    except DjangoValidationError as error:
        raise ValidationError({"username": error.messages}) from error
    if "@" in username:
        raise ValidationError({"username": "El nombre de usuario no puede contener '@'."})
    if account_model.objects.filter(username__iexact=username).exclude(pk=account.pk).exists():
        raise ValidationError({"username": "El nombre de usuario ya está en uso."})
    account.username = username


def _check_email(profile, email):
    if email and email != profile.email:
        duplicates = User.objects.filter(email__iexact=email).exclude(pk=profile.pk)
        if duplicates.exists():
            raise ValidationError({"email": "El correo electrónico ya está en uso."})


def _role_for_assignment(role):
    selected = Role.objects.select_for_update().filter(pk=role.pk, is_active=True).first()
    if selected is None:
        raise ValidationError({"role": "Selecciona un rol activo."})
    return selected


def _department_for_assignment(department):
    if department is None:
        return None

    selected = (
        CatalogEntry.objects.select_for_update()
        .filter(
            pk=department.pk,
            category=CatalogEntry.Category.DEPARTMENT,
            is_active=True,
        )
        .first()
    )
    if selected is None:
        raise ValidationError({"department_id": "Selecciona un departamento activo del catálogo."})
    return selected


def _set_password(account, password):
    try:
        validate_password(password, user=account)
    except DjangoValidationError as error:
        raise ValidationError({"password": error.messages}) from error
    account.set_password(password)


def _blacklist_refresh_tokens(account):
    token_ids = OutstandingToken.objects.filter(
        user_id=account.pk, expires_at__gt=now(), blacklistedtoken__isnull=True
    ).values_list("pk", flat=True)
    BlacklistedToken.objects.bulk_create(
        [BlacklistedToken(token_id=token_id) for token_id in token_ids],
        ignore_conflicts=True,
    )


def _locked_profile(profile_id):
    return get_object_or_404(User.objects.select_for_update(), pk=profile_id)


def _locked_account(profile):
    if profile.account_id is None:
        return None
    return get_user_model().objects.select_for_update().get(pk=profile.account_id)


@transaction.atomic
def create_account(actor, data):
    _lock_account_management(actor)

    email = data.get("email") or None
    department = _department_for_assignment(data.get("department"))
    profile = User(
        name=data["name"],
        role=_role_for_assignment(data["role"]),
        status=data.get("status", User.UserStatus.ACTIVE),
        department=department,
        dept=department.name if department else "",
    )
    _check_email(profile, email)
    profile.email = email

    account = get_user_model()(email=email or "", is_active=profile.is_active)
    _set_username(account, data["username"])
    _set_password(account, data["password"])
    account.save()
    profile.account = account
    profile.save()

    _audit(actor, profile, "created")
    return profile


@transaction.atomic
def update_account(actor, profile_id, data):
    _lock_account_management(actor)

    profile = _locked_profile(profile_id)
    account = _locked_account(profile)
    changes = {
        field: data[field] for field in ("name", "email", "role", "department") if field in data
    }
    if "email" in changes:
        changes["email"] = changes["email"] or None
        _check_email(profile, changes["email"])
    if "role" in changes:
        role = changes["role"]
        if role.pk == profile.role_id:
            del changes["role"]
        else:
            changes["role"] = _role_for_assignment(role)
    if "department" in changes:
        department = changes["department"]
        department_id = department.pk if department else None
        if department_id == profile.department_id:
            del changes["department"]
        else:
            department = _department_for_assignment(department)
            changes["department"] = department
            changes["dept"] = department.name if department else ""

    for field, value in changes.items():
        setattr(profile, field, value)

    if account is None and "username" in data:
        account = get_user_model()(email=profile.email or "", is_active=profile.is_active)
        _set_username(account, data["username"])
        account.set_unusable_password()
        account.save()
        profile.account = account
        changes["account"] = account
    elif account is not None:
        account_changes = []
        if "username" in data:
            _set_username(account, data["username"])
            account_changes.append("username")
        if "email" in changes:
            account.email = profile.email or ""
            account_changes.append("email")
        if account_changes:
            account.save(update_fields=account_changes)

    if changes:
        profile.save(update_fields=changes)
    if changes or "username" in data:
        _audit(actor, profile, "updated")
    return profile


def _protect_last_superuser(profile, account):
    if not (account.is_superuser and account.is_active and profile.is_active):
        return

    other_superusers = (
        get_user_model()
        .objects.filter(
            is_superuser=True,
            is_active=True,
            profile__status=User.UserStatus.ACTIVE,
        )
        .exclude(pk=account.pk)
    )
    if not any(user.password and user.has_usable_password() for user in other_superusers):
        raise AccountConflict("No se puede desactivar el último superusuario activo.")


@transaction.atomic
def set_account_active(actor, profile_id, active):
    _lock_account_management(actor)

    profile = _locked_profile(profile_id)
    account = _locked_account(profile)
    if account is not None:
        if not active:
            _protect_last_superuser(profile, account)
            _blacklist_refresh_tokens(account)
        account.is_active = active
        account.save(update_fields=["is_active"])

    profile.status = User.UserStatus.ACTIVE if active else User.UserStatus.INACTIVE
    profile.save(update_fields=["status"])
    _audit(actor, profile, "activated" if active else "deactivated")
    return profile


@transaction.atomic
def set_account_password(actor, profile_id, password):
    _lock_account_management(actor)

    profile = _locked_profile(profile_id)
    account = _locked_account(profile)
    if account is None:
        raise AccountConflict("Asigna un nombre de usuario antes de establecer la contraseña.")

    _set_password(account, password)
    account.save(update_fields=["password"])
    _blacklist_refresh_tokens(account)
    _audit(actor, profile, "password_set")
