from django.urls import re_path

from spa.views import app_page

app_name = "spa"

urlpatterns = [
    # Everything outside /api/ (and /api itself) is a page of the React app.
    re_path(r"^(?!api(?:/|$))(?P<path>.*)$", app_page, name="app-page"),
]
