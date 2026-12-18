from django.urls import path

from . import metric_views, views

urlpatterns = [
    path("models/", views.ModelListView.as_view(), name="model-list"),
    path("models/<str:model_id>/", views.ModelDetailView.as_view(), name="model-detail"),
    path(
        "models/<str:model_id>/metrics/",
        metric_views.MetricListView.as_view(),
        name="model-metric-list",
    ),
    path(
        "models/<str:model_id>/metrics/<str:metric_id>/",
        metric_views.MetricDetailView.as_view(),
        name="model-metric-detail",
    ),
    path(
        "models/<str:model_id>/versions/",
        views.ModelVersionListView.as_view(),
        name="model-version-list",
    ),
    path(
        "models/<str:model_id>/versions/<str:model_version_id>/",
        views.ModelVersionDetailView.as_view(),
        name="model-version-detail",
    ),
    path(
        "datasets/<str:dataset_id>/models/",
        views.DatasetLinkedModelListView.as_view(),
        name="dataset-linked-model-list",
    ),
]
