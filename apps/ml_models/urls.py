from django.urls import path

from . import views

urlpatterns = [
    path("models/", views.ModelListView.as_view(), name="model-list"),
    path("models/<str:model_id>/", views.ModelDetailView.as_view(), name="model-detail"),
]
