"""Root URL configuration: the API lives under /api/; every other page is the React app."""

from django.urls import include, path

urlpatterns = [
    path("api/", include("trips.api.urls")),
    path("", include("spa.urls")),
]
