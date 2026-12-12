"""Validation shared by dataset versions and their API."""

import json
import re
from datetime import date, datetime
from ipaddress import ip_address
from urllib.parse import urlsplit

from django.conf import settings
from django.core.exceptions import ValidationError

_BUCKET = re.compile(r"[a-z0-9][a-z0-9.-]{1,61}[a-z0-9]")
_IP_ADDRESS = re.compile(r"[0-9]+(?:\.[0-9]+){3}")
_RESERVED_PREFIXES = ("xn--", "sthree-", "amzn-s3-demo-")
_RESERVED_SUFFIXES = ("-s3alias", "--ol-s3", ".mrap", "--x-s3", "--table-s3")
_KEY_SEGMENT = re.compile(r"[A-Za-z0-9._~-]+")
_SHA256 = re.compile(r"[0-9a-f]{64}")
VERSION_LABEL_PATTERN = r"(?s)\A\S(?:.*\S)?\Z"


def validate_version_label(value):
    if (
        not isinstance(value, str)
        or "\0" in value
        or not re.fullmatch(VERSION_LABEL_PATTERN, value)
    ):
        raise ValidationError("La etiqueta de versión no puede estar vacía.")


def available_version_label(reserved, base, max_length=100):
    if base not in reserved:
        return base

    index = 2
    while True:
        suffix = f"_{index}"
        candidate = f"{base[: max_length - len(suffix)]}{suffix}"
        if candidate not in reserved:
            return candidate
        index += 1


def _validate_s3_uri(value):
    if not value.startswith("s3://"):
        return False

    bucket, separator, key = value[5:].partition("/")
    if (
        not _BUCKET.fullmatch(bucket)
        or ".." in bucket
        or _IP_ADDRESS.fullmatch(bucket)
        or bucket.startswith(_RESERVED_PREFIXES)
        or bucket.endswith(_RESERVED_SUFFIXES)
    ):
        raise ValidationError("El nombre del bucket S3 no es válido.")

    segments = key.rstrip("/").split("/")
    if (
        not separator
        or len(key) > 1024
        or not key
        or "//" in key
        or any(
            segment in {".", ".."} or not _KEY_SEGMENT.fullmatch(segment) for segment in segments
        )
    ):
        raise ValidationError("La clave S3 debe identificar un objeto de hasta 1024 caracteres.")

    return True


def _validate_https_uri(value):
    if not value.startswith("https://"):
        return False

    try:
        parsed = urlsplit(value)
        port = parsed.port
    except ValueError as error:
        raise ValidationError("La referencia HTTPS no es válida.") from error

    if (
        parsed.scheme != "https"
        or not parsed.hostname
        or parsed.username is not None
        or parsed.password is not None
        or port is not None
        and not 1 <= port <= 65535
        or "\\" in value
        or any(character.isspace() or ord(character) < 32 for character in value)
    ):
        raise ValidationError("La referencia HTTPS no es válida.")

    hostname = parsed.hostname.rstrip(".")
    if not hostname:
        raise ValidationError("La referencia HTTPS no es válida.")

    try:
        ip_address(hostname)
    except ValueError:
        labels = hostname.split(".")
        if (
            len(labels) < 2
            or len(labels) == 4
            and all(label.isdigit() for label in labels)
            or any(
                not label
                or len(label) > 63
                or not re.fullmatch(r"[A-Za-z0-9](?:[A-Za-z0-9-]*[A-Za-z0-9])?", label)
                for label in labels
            )
        ):
            raise ValidationError("La referencia HTTPS no es válida.")

    return True


def validate_storage_uri(value, version_number=None):
    """Validate an external reference without resolving or accessing it."""
    if not isinstance(value, str) or len(value) > 2048:
        raise ValidationError("Utiliza una referencia HTTPS o s3:// válida.")

    if not _validate_s3_uri(value) and not _validate_https_uri(value):
        raise ValidationError("Utiliza una referencia HTTPS o s3:// válida.")

    if value.startswith("s3://") and version_number is not None:
        bucket = value[5:].partition("/")[0]
        if bucket not in settings.DATASET_VERSION_ALLOWED_S3_BUCKETS:
            raise ValidationError("El bucket S3 no está autorizado para registrar versiones.")


def validate_checksum(value):
    if value is None:
        return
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


def validate_temporal_metadata(metadata, types):
    if not isinstance(types, dict):
        raise ValidationError("metadata_types debe ser un objeto JSON.")

    for key, kind in types.items():
        value = metadata.get(key) if isinstance(metadata, dict) else None
        if kind not in ("date", "datetime") or not isinstance(value, str):
            raise ValidationError(f"Indica un tipo temporal y un valor de texto para «{key}».")

        try:
            if kind == "date" and re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}", value):
                date.fromisoformat(value)
                continue
            if kind == "datetime" and re.fullmatch(
                r"[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}"
                r"(?::[0-9]{2}(?:\.[0-9]{1,6})?)?(?:Z|[+-](?:[01][0-9]|2[0-3]):[0-5][0-9])",
                value,
            ):
                datetime.fromisoformat(value)
                continue
        except ValueError:
            pass

        format_hint = "AAAA-MM-DD" if kind == "date" else "ISO 8601 con desfase horario o Z"
        raise ValidationError(f"«{key}» debe tener un valor válido en formato {format_hint}.")
