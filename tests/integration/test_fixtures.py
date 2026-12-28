from fastapi.testclient import TestClient


def test_auth_headers_authenticates_user(client: TestClient, auth_headers) -> None:
    headers = auth_headers()

    response = client.get("/api/v1/auth/me", headers=headers)

    assert response.status_code == 200
    assert response.json()["email"] == "user0@example.com"


def test_db_session_rolls_back_between_tests(client: TestClient, auth_headers) -> None:
    # A second test gets its own transaction; registering user0 again must succeed
    # because the previous test's insert was rolled back.
    headers = auth_headers()

    response = client.get("/api/v1/auth/me", headers=headers)

    assert response.status_code == 200
    assert response.json()["email"] == "user0@example.com"
