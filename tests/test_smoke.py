from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.main import app


def test_app_imports() -> None:
    assert isinstance(app, FastAPI)
    assert app.title == "Deterministic Password Manager"


def test_openapi_schema_is_generated() -> None:
    client = TestClient(app)
    response = client.get("/openapi.json")

    assert response.status_code == 200
    assert response.json()["info"]["title"] == "Deterministic Password Manager"
