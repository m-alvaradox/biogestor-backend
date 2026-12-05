import re
from base64 import urlsafe_b64decode, urlsafe_b64encode
from datetime import datetime
from uuid import UUID

from django.core import signing
from django.db.models import Q
from django.utils.timezone import is_aware
from rest_framework.exceptions import ParseError
from rest_framework.pagination import PageNumberPagination


class DatasetPagination(PageNumberPagination):
    page_size = 10
    page_size_query_param = "page_size"
    max_page_size = 100


_CURSOR_SALT = "biogestor.dataset-versions.cursor"
_CURSOR_PATTERN = re.compile(r"[A-Za-z0-9_-]{1,1024}")
_LIMIT_PATTERN = re.compile(r"[0-9]{1,3}")


def _base64url(value):
    return urlsafe_b64encode(value).decode("ascii").rstrip("=")


def _encode_cursor(dataset_id, version):
    signed = signing.Signer(salt=_CURSOR_SALT).sign_object(
        [dataset_id, version.created_at.isoformat(), str(version.pk)]
    )
    return _base64url(signed.encode("ascii"))


def _decode_cursor(token, dataset_id):
    try:
        if not _CURSOR_PATTERN.fullmatch(token):
            raise ValueError
        signed = urlsafe_b64decode(token + "=" * (-len(token) % 4))
        if _base64url(signed) != token:
            raise ValueError
        signer = signing.Signer(salt=_CURSOR_SALT)
        parent_id, timestamp, version_id = signer.unsign_object(signed.decode("ascii"))
        position = datetime.fromisoformat(timestamp)
        identifier = UUID(version_id)
        if parent_id != dataset_id or not is_aware(position) or str(identifier) != version_id:
            raise ValueError
    except (signing.BadSignature, ValueError, TypeError) as error:
        raise ParseError("El cursor no es válido para esta colección.") from error
    return position, identifier


def paginate_dataset_versions(queryset, params, dataset_id):
    """Return a keyset page and the signed cursor for the next one."""
    if set(params) - {"cursor", "limit"} or any(len(values) != 1 for _, values in params.lists()):
        raise ParseError("La consulta solo admite los parámetros limit y cursor una vez cada uno.")

    raw_limit = params.get("limit", "20")
    if not _LIMIT_PATTERN.fullmatch(raw_limit) or not 1 <= (limit := int(raw_limit)) <= 100:
        raise ParseError("limit debe ser un entero entre 1 y 100.")

    if "cursor" in params:
        created_at, identifier = _decode_cursor(params["cursor"], dataset_id)
        queryset = queryset.filter(
            Q(created_at__lt=created_at) | Q(created_at=created_at, id__lt=identifier)
        )

    versions = list(queryset.order_by("-created_at", "-id")[: limit + 1])
    if len(versions) <= limit:
        return versions, None
    page = versions[:limit]
    return page, _encode_cursor(dataset_id, page[-1])
