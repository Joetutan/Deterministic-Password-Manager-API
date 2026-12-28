from collections.abc import Callable

from fastapi.testclient import TestClient


def _create_account(
    client: TestClient,
    headers: dict[str, str],
    *,
    alias: str,
    username: str,
    system_name: str = "github.com",
) -> None:
    response = client.post(
        "/api/v1/vault",
        headers=headers,
        data={
            "symbols": "false",
            "master_password": f"{username}-master-password",
            "account_alias": alias,
            "username": username,
            "system_name": system_name,
        },
    )
    assert response.status_code == 201, response.text


def test_user_cannot_delete_another_users_alias(
    client: TestClient, auth_headers: Callable[..., dict[str, str]]
) -> None:
    headers_a = auth_headers(username="alice", email="alice@example.com")
    headers_b = auth_headers(username="bob", email="bob@example.com")

    _create_account(client, headers_b, alias="shared-alias", username="bob")

    response = client.delete("/api/v1/vault/shared-alias", headers=headers_a)
    assert response.status_code == 404

    # Bob's account is untouched.
    response = client.post(
        "/api/v1/vault/shared-alias/generate",
        headers=headers_b,
        data={"master_password": "bob-master-password"},
    )
    assert response.status_code == 200


def test_user_cannot_generate_password_for_another_users_alias(
    client: TestClient, auth_headers: Callable[..., dict[str, str]]
) -> None:
    headers_a = auth_headers(username="alice", email="alice@example.com")
    headers_b = auth_headers(username="bob", email="bob@example.com")

    _create_account(client, headers_b, alias="bob-only", username="bob")

    response = client.post(
        "/api/v1/vault/bob-only/generate",
        headers=headers_a,
        data={"master_password": "alice-master-password"},
    )
    assert response.status_code == 404


def test_user_list_never_includes_other_users_accounts(
    client: TestClient, auth_headers: Callable[..., dict[str, str]]
) -> None:
    headers_a = auth_headers(username="alice", email="alice@example.com")
    headers_b = auth_headers(username="bob", email="bob@example.com")

    _create_account(client, headers_b, alias="bob-only", username="bob")

    response = client.request(
        "GET",
        "/api/v1/vault",
        headers=headers_a,
        params={"master_password": "alice-master-password"},
    )
    assert response.status_code == 200
    assert response.json() == []


def test_two_users_can_share_an_alias_and_only_see_their_own(
    client: TestClient, auth_headers: Callable[..., dict[str, str]]
) -> None:
    headers_a = auth_headers(username="alice", email="alice@example.com")
    headers_b = auth_headers(username="bob", email="bob@example.com")

    _create_account(client, headers_a, alias="shared-alias", username="alice")
    _create_account(client, headers_b, alias="shared-alias", username="bob")

    list_a = client.request(
        "GET",
        "/api/v1/vault",
        headers=headers_a,
        params={"master_password": "alice-master-password"},
    )
    list_b = client.request(
        "GET",
        "/api/v1/vault",
        headers=headers_b,
        params={"master_password": "bob-master-password"},
    )

    assert list_a.status_code == 200
    assert list_b.status_code == 200
    assert [account["account_alias"] for account in list_a.json()] == ["shared-alias"]
    assert [account["account_alias"] for account in list_b.json()] == ["shared-alias"]

    pass_a = client.post(
        "/api/v1/vault/shared-alias/generate",
        headers=headers_a,
        data={"master_password": "alice-master-password"},
    )
    pass_b = client.post(
        "/api/v1/vault/shared-alias/generate",
        headers=headers_b,
        data={"master_password": "bob-master-password"},
    )
    assert pass_a.status_code == 200
    assert pass_b.status_code == 200


def test_same_user_cannot_create_duplicate_alias(
    client: TestClient, auth_headers: Callable[..., dict[str, str]]
) -> None:
    headers = auth_headers()

    _create_account(client, headers, alias="duplicate", username="alice")
    response = client.post(
        "/api/v1/vault",
        headers=headers,
        data={
            "symbols": "false",
            "master_password": "alice-master-password",
            "account_alias": "duplicate",
            "username": "alice",
            "system_name": "github.com",
        },
    )
    assert response.status_code == 409
