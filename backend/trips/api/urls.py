from django.urls import path

from trips.api.views import HealthView

app_name = "trips_api"

urlpatterns = [
    path("health/", HealthView.as_view(), name="health"),
]
