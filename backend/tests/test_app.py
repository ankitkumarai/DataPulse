"""Application composition and HTTP contract tests without an external server."""

from fastapi import FastAPI
from fastapi.testclient import TestClient

from backend.app.core.config import Settings


def test_application_import() -> None:
    from backend.app.main import app

    assert isinstance(app, FastAPI)
    assert app.version == "0.1.0"


def test_health() -> None:
    from backend.app.main import create_app

    with TestClient(create_app()) as client:
        response = client.get("/health")
    assert response.status_code == 200
    assert response.json() == {"status": "ok"}
    assert response.headers["content-type"] == "application/json"


def test_application_uses_settings() -> None:
    from backend.app.main import create_app

    app = create_app(Settings(app_name="Test application", debug=True))
    assert app.title == "Test application"
    assert app.debug is True


def test_unknown_route_returns_standard_error() -> None:
    from backend.app.main import create_app

    with TestClient(create_app()) as client:
        response = client.get("/missing")
    assert response.status_code == 404
    assert response.json() == {"detail": "Not Found"}
