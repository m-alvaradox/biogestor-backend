"""Validation shared by dataset versions and their API."""

import json
import re

from django.conf import settings
from django.core.exceptions import ValidationError

_BUCKET = re.compile(r"[a-z0-9][a-z0-9.-]{1,61}[a-z0-9]")
_IP_ADDRESS = re.compile(r"[0-9]+(?:\.[0-9]+){3}")
_RESERVED_PREFIXES = ("xn--", "sthree-", "amzn-s3-demo-")
_RESERVED_SUFFIXES = ("-s3alias", "--ol-s3", ".mrap", "--x-s3", "--table-s3")
_KEY_SEGMENT = re.compile(r"[A-Za-z0-9._~-]+")
_SHA256 = re.compile(r"[0-9a-f]{64}")


def validate_storage_uri(value, version_number):
    """Validate a stable object reference without contacting S3."""
    if not isinstance(value, str) or len(value) > 2048 or not value.startswith("s3://"):
        raise ValidationError("Utiliza una referencia de objeto s3://<bucket>/<clave>.")

    bucket, separator, key = value[5:].partition("/")
    if (
        not _BUCKET.fullmatch(bucket)
        or ".." in bucket
        or _IP_ADDRESS.fullmatch(bucket)
        or bucket.startswith(_RESERVED_PREFIXES)
        or bucket.endswith(_RESERVED_SUFFIXES)
    ):
        raise ValidationError("El nombre del bucket S3 no es válido.")

    segments = key.split("/")
    if (
        not separator
        or len(key) > 1024
        or any(
            segment in {".", ".."} or not _KEY_SEGMENT.fullmatch(segment) for segment in segments
        )
    ):
        raise ValidationError("La clave S3 debe identificar un objeto de hasta 1024 caracteres.")

    if f"v{version_number}" not in segments[:-1]:
        raise ValidationError("Incluye el segmento v<version_number> antes del archivo.")

    if bucket not in settings.DATASET_VERSION_ALLOWED_S3_BUCKETS:
        raise ValidationError("El bucket S3 no está autorizado para registrar versiones.")


def validate_checksum(value):
    if not isinstance(value, str) or not _SHA256.fullmatch(value):
        raise ValidationError("Introduce un SHA-256 de 64 caracteres hexadecimales en minúsculas.")


def validate_metadata_object(value):
    if not isinstance(value, dict):
        raise ValidationError("metadata debe ser un objeto JSON.")

    try:
        # JSONB requires UTF-8 text and finite JSON numbers.
        json.dumps(value, allow_nan=False, ensure_ascii=False).encode("utf-8")
    except (TypeError, ValueError, RecursionError) as error:
        raise ValidationError("metadata debe poder almacenarse como JSON válido.") from error

    pending = [value]
    while pending:
        item = pending.pop()
        if isinstance(item, dict):
            pending.extend(item.keys())
            pending.extend(item.values())
        elif isinstance(item, list):
            pending.extend(item)
        elif isinstance(item, tuple):
            raise ValidationError("metadata solo puede contener valores JSON.")
        elif isinstance(item, str) and "\0" in item:
            raise ValidationError("metadata no puede contener caracteres nulos.")


def validate_dataset_metadata(value):
    validate_metadata_object(value)

    pending = [value]
    while pending:
        item = pending.pop()
        if isinstance(item, dict):
            for key, nested_value in item.items():
                if not isinstance(key, str) or not key.strip():
                    raise ValidationError(
                        "Los nombres de campo de metadata deben ser texto no vacío."
                    )
                pending.append(nested_value)
        elif isinstance(item, (list, tuple)):
            pending.extend(item)
