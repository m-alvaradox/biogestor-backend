from django.urls import path

from . import views

urlpatterns = [
    path(
        "catalogs/<str:category>/",
        views.CatalogEntryListView.as_view(),
        name="catalog-entry-list",
    ),
]
