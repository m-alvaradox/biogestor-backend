"""Rutas principales de BioGestor."""

from django.contrib import admin
from django.urls import include, path

urlpatterns = [
    path("admin/", admin.site.urls),
    path("api/v1/", include("apps.core.urls")),
    path("api/v1/", include("apps.datasets.urls")),
    path("api/v1/", include("apps.catalogs.urls")),
    path("api/v1/", include("apps.ml_models.urls")),
    path("api/v1/", include("apps.users.urls")),
]
