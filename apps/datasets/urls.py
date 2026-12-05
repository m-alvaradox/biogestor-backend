from django.urls import path

from . import views

urlpatterns = [
    path(
        "datasets/<str:dataset_id>/versions/",
        views.DatasetVersionListView.as_view(),
        name="dataset-version-list",
    ),
    path(
        "datasets/<str:dataset_id>/versions/<str:dataset_version_id>/",
        views.DatasetVersionDetailView.as_view(),
        name="dataset-version-detail",
    ),
    path("datasets/", views.DatasetListView.as_view(), name="dataset-list"),
    path("datasets/<int:pk>/", views.DatasetDetailView.as_view(), name="dataset-detail"),
]
