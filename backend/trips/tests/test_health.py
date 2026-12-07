from rest_framework.test import APIClient


def test_health_returns_ok() -> None:
    response = APIClient().get("/api/health/")

    assert response.status_code == 200
    assert response["Content-Type"] == "application/json"
    assert response.json() == {"status": "ok"}


def test_health_rejects_post() -> None:
    response = APIClient().post("/api/health/", {}, format="json")

    assert response.status_code == 405


def test_unknown_api_path_is_404() -> None:
    assert APIClient().get("/api/does-not-exist/").status_code == 404
