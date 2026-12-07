from django.urls import path

from trips.api.views import AnalyzeTripView, GeocodeView, HealthView

app_name = "trips_api"

urlpatterns = [
    path("health/", HealthView.as_view(), name="health"),
    path("geocode/", GeocodeView.as_view(), name="geocode"),
    path("trips/analyze/", AnalyzeTripView.as_view(), name="analyze-trip"),
]
