import itertools
import secrets
from collections.abc import Callable, Generator
from pathlib import Path

import pytest
from alembic import command
from alembic.config import Config
from fastapi.testclient import TestClient
from sqlalchemy import Engine, create_engine
from sqlalchemy.orm import Session

from app.config.auth_security import security
from app.config.database import get_db
from app.config.env_settings import settings
from app.main import app

PROJECT_ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture(scope="session")
def _apply_migrations() -> None:
    """Ensure the test database schema matches the migrations."""
    alembic_config = Config(str(PROJECT_ROOT / "alembic.ini"))
    alembic_config.set_main_option("script_location", str(PROJECT_ROOT / "migrations"))
    command.upgrade(alembic_config, "head")


@pytest.fixture(scope="session")
def engine(_apply_migrations: None) -> Generator[Engine, None, None]:
    test_engine = create_engine(settings.database_url, pool_pre_ping=True)
    try:
        yield test_engine
    finally:
        test_engine.dispose()


@pytest.fixture
def db_session(engine: Engine) -> Generator[Session, None, None]:
    """Session whose commits are contained in a savepoint and rolled back after the test."""
    connection = engine.connect()
    transaction = connection.begin()
    session = Session(
        bind=connection,
        join_transaction_mode="create_savepoint",
        autoflush=False,
        expire_on_commit=False,
    )
    try:
        yield session
    finally:
        session.close()
        transaction.rollback()
        connection.close()


@pytest.fixture
def client(db_session: Session) -> Generator[TestClient, None, None]:
    def override_get_db() -> Generator[Session, None, None]:
        yield db_session

    app.dependency_overrides[get_db] = override_get_db
    try:
        with TestClient(app) as test_client:
            yield test_client
    finally:
        app.dependency_overrides.clear()


@pytest.fixture
def auth_headers(client: TestClient) -> Callable[..., dict[str, str]]:
    """Factory that registers a user and returns bearer-token headers.

    Tokens are minted directly via the security helper because the MFA-aware
    login flow is implemented in Phase 1 §2; update this helper once that lands.
    """
    counter = itertools.count()

    def _make(
        username: str | None = None,
        email: str | None = None,
        password: str | None = None,
    ) -> dict[str, str]:
        index = next(counter)
        username = username or f"user{index}"
        email = email or f"user{index}@example.com"
        password = password or secrets.token_urlsafe(16)

        response = client.post(
            "/api/v1/auth/register",
            json={"username": username, "email": email, "password": password},
        )
        assert response.status_code == 201, response.text
        user_id = response.json()["id"]

        token = security.create_access_token(user_id)
        return {"Authorization": f"Bearer {token}"}

    return _make
