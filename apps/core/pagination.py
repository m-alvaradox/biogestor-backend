"""Signed keyset pagination for catalogs ordered by creation time."""

import re
from base64 import urlsafe_b64decode, urlsafe_b64encode
from datetime import datetime
from uuid import UUID

from django.core import signing
from django.db.models import Q
from django.utils.timezone import is_aware
from rest_framework.exceptions import ParseError

_CURSOR_PATTERN = re.compile(r"[A-Za-z0-9_-]{1,1024}")
_LIMIT_PATTERN = re.compile(r"[0-9]{1,3}")


def _base64url(value):
    return urlsafe_b64encode(value).decode("ascii").rstrip("=")


def _encode_cursor(salt, scope, item):
    signed = signing.Signer(salt=salt).sign_object(
        [*scope, item.created_at.isoformat(), str(item.pk)]
    )
    return _base64url(signed.encode("ascii"))


def _decode_cursor(token, salt, scope):
    try:
        if not _CURSOR_PATTERN.fullmatch(token):
            raise ValueError
        signed = urlsafe_b64decode(token + "=" * (-len(token) % 4))
        if _base64url(signed) != token:
            raise ValueError
        signer = signing.Signer(salt=salt)
        *cursor_scope, timestamp, record_id = signer.unsign_object(signed.decode("ascii"))
        position = datetime.fromisoformat(timestamp)
        identifier = UUID(record_id)
        if cursor_scope != list(scope) or not is_aware(position) or str(identifier) != record_id:
            raise ValueError
    except (signing.BadSignature, ValueError, TypeError) as error:
        raise ParseError("El cursor no es válido para esta colección.") from error
    return position, identifier


def keyset_page(queryset, params, *, salt, scope=()):
    """Return a page and a signed continuation bound to the collection."""
    if set(params) - {"cursor", "limit"} or any(len(values) != 1 for _, values in params.lists()):
        raise ParseError("La consulta solo admite los parámetros limit y cursor una vez cada uno.")

    raw_limit = params.get("limit", "20")
    if not _LIMIT_PATTERN.fullmatch(raw_limit) or not 1 <= (limit := int(raw_limit)) <= 100:
        raise ParseError("limit debe ser un entero entre 1 y 100.")

    if "cursor" in params:
        created_at, identifier = _decode_cursor(params["cursor"], salt, scope)
        queryset = queryset.filter(
            Q(created_at__lt=created_at) | Q(created_at=created_at, id__lt=identifier)
        )

    records = list(queryset.order_by("-created_at", "-id")[: limit + 1])
    if len(records) <= limit:
        return records, None
    page = records[:limit]
    return page, _encode_cursor(salt, scope, page[-1])
