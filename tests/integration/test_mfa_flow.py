import secrets
from datetime import UTC, datetime, timedelta

import jwt
import pyotp
import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from app.config.env_settings import settings
from app.models.user_model import User


def _wrong_code(secret: str) -> str:
    current = int(pyotp.TOTP(secret).now())
    return f"{(current + 1) % 1_000_000:06d}"


@pytest.fixture
def mfa_user(client: TestClient, db_session: Session):
    password = secrets.token_urlsafe(24)
    response = client.post(
        "/api/v1/auth/register",
        json={"username": "mfa", "email": "mfa@example.com", "password": password},
    )
    assert response.status_code == 201
    user_id = response.json()["id"]

    user = db_session.get(User, user_id)
    user.totp_secret = pyotp.random_base32()
    db_session.commit()
    return user, password


def _login(client: TestClient, user: User, password: str) -> str:
    response = client.post(
        "/api/v1/auth/login",
        data={"username": user.email, "password": password},
    )
    assert response.status_code == 200
    return response.json()["challenge_token"]


def test_login_returns_mfa_challenge_not_access_token(client, mfa_user):
    user, password = mfa_user
    response = client.post(
        "/api/v1/auth/login",
        data={"username": user.email, "password": password},
    )
    assert response.status_code == 200
    body = response.json()
    assert body["mfa_required"] is True
    assert body["challenge_token"]
    assert "access_token" not in body


def test_challenge_token_cannot_call_me(client, mfa_user):
    user, password = mfa_user
    challenge = _login(client, user, password)
    response = client.get("/api/v1/auth/me", headers={"Authorization": f"Bearer {challenge}"})
    assert response.status_code == 401


def test_verify_totp_issues_access_token(client, mfa_user):
    user, password = mfa_user
    challenge = _login(client, user, password)

    wrong = client.post(
        "/api/v1/auth/verify-totp",
        json={"challenge_token": challenge, "code": _wrong_code(user.totp_secret)},
    )
    assert wrong.status_code == 401

    code = pyotp.TOTP(user.totp_secret).now()
    ok = client.post(
        "/api/v1/auth/verify-totp",
        json={"challenge_token": challenge, "code": code},
    )
    assert ok.status_code == 200
    token = ok.json()["access_token"]
    me = client.get("/api/v1/auth/me", headers={"Authorization": f"Bearer {token}"})
    assert me.status_code == 200
    assert me.json()["email"] == user.email


def test_tampered_challenge_token_rejected(client, mfa_user):
    user, password = mfa_user
    challenge = _login(client, user, password)
    tampered = f"{challenge[:-1]}{'A' if challenge[-1] != 'A' else 'B'}"

    response = client.post(
        "/api/v1/auth/verify-totp",
        json={"challenge_token": tampered, "code": pyotp.TOTP(user.totp_secret).now()},
    )
    assert response.status_code == 401


def test_expired_challenge_token_rejected(client, mfa_user):
    user, _ = mfa_user
    expired = jwt.encode(
        {
            "sub": str(user.id),
            "exp": datetime.now(UTC) - timedelta(minutes=1),
            "type": "mfa_challenge",
        },
        settings.jwt_secret,
        algorithm=settings.jwt_algorithm,
    )

    response = client.post(
        "/api/v1/auth/verify-totp",
        json={"challenge_token": expired, "code": pyotp.TOTP(user.totp_secret).now()},
    )
    assert response.status_code == 401


def test_access_token_rejected_as_challenge_token(client, mfa_user):
    user, _ = mfa_user
    from app.config.auth_security import security

    access = security.create_access_token(user.id)

    response = client.post(
        "/api/v1/auth/verify-totp",
        json={"challenge_token": access, "code": pyotp.TOTP(user.totp_secret).now()},
    )
    assert response.status_code == 401


def test_totp_lockout_after_five_failures(client, mfa_user):
    user, password = mfa_user
    challenge = _login(client, user, password)
    wrong_code = _wrong_code(user.totp_secret)

    for _ in range(5):
        response = client.post(
            "/api/v1/auth/verify-totp",
            json={"challenge_token": challenge, "code": wrong_code},
        )
        assert response.status_code == 401

    # Locked out even with a valid code.
    locked = client.post(
        "/api/v1/auth/verify-totp",
        json={"challenge_token": challenge, "code": pyotp.TOTP(user.totp_secret).now()},
    )
    assert locked.status_code == 429


def test_successful_verify_resets_failed_attempts(client, mfa_user, db_session):
    user, password = mfa_user
    challenge = _login(client, user, password)

    for _ in range(2):
        response = client.post(
            "/api/v1/auth/verify-totp",
            json={"challenge_token": challenge, "code": _wrong_code(user.totp_secret)},
        )
        assert response.status_code == 401

    ok = client.post(
        "/api/v1/auth/verify-totp",
        json={"challenge_token": challenge, "code": pyotp.TOTP(user.totp_secret).now()},
    )
    assert ok.status_code == 200

    db_session.expire_all()
    refreshed = db_session.get(User, user.id)
    assert refreshed is not None
    assert refreshed.totp_failed_attempts == 0
    assert refreshed.totp_locked_until is None
