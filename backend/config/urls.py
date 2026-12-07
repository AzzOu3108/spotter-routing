"""Root URL configuration: every backend endpoint lives under /api/."""

from django.urls import include, path

urlpatterns = [
    path("api/", include("trips.api.urls")),
]
