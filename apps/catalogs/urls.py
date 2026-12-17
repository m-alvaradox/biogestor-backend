from django.urls import path

from . import views

urlpatterns = [
    path(
        "catalogs/<str:category>/",
        views.CatalogEntryListView.as_view(),
        name="catalog-entry-list",
    ),
    path(
        "catalogs/<str:category>/<uuid:pk>/",
        views.CatalogEntryDetailView.as_view(),
        name="catalog-entry-detail",
    ),
    path(
        "settings/organization/",
        views.OrganizationSettingsView.as_view(),
        name="organization-settings",
    ),
]
