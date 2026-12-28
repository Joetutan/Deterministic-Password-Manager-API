from collections.abc import Callable

from fastapi.testclient import TestClient


def test_empty_vault_returns_200_and_empty_list(
    client: TestClient, auth_headers: Callable[..., dict[str, str]]
) -> None:
    headers = auth_headers()
    response = client.request(
        "GET",
        "/api/v1/vault",
        headers=headers,
        params={"master_password": "correct-horse-battery-staple"},
    )
    assert response.status_code == 200
    assert response.json() == []
