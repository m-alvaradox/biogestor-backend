"""Problem Details responses scoped to the dataset version API."""

import logging

from rest_framework.exceptions import APIException

from apps.core.problems import ProblemDetailsMixin


class DatasetVersionConflict(APIException):
    status_code = 409
    default_detail = "El número de versión ya está registrado en este dataset."


class DatasetVersionProblemMixin(ProblemDetailsMixin):
    problem_logger = logging.getLogger(__name__)
    problem_resource = "DatasetVersion"
    problem_conflict_title = "Clave duplicada"
