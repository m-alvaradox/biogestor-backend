"""Rutas principales de BioGestor."""

from django.contrib import admin
from django.urls import include, path
from drf_spectacular.views import SpectacularAPIView, SpectacularSwaggerSplitView

urlpatterns = [
    path("admin/", admin.site.urls),
    path("api/v1/schema/", SpectacularAPIView.as_view(), name="openapi-schema"),
    path(
        "api/v1/docs/",
        SpectacularSwaggerSplitView.as_view(url_name="openapi-schema"),
        name="swagger-ui",
    ),
    path("api/v1/", include("apps.core.urls")),
    path("api/v1/", include("apps.datasets.urls")),
    path("api/v1/", include("apps.catalogs.urls")),
    path("api/v1/", include("apps.ml_models.urls")),
    path("api/v1/", include("apps.users.urls")),
]
