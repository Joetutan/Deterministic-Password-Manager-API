from collections.abc import Callable

from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api.auth_dependencies import get_user_meta
from app.models.user_model import User


def test_registered_users_get_distinct_salts(
    client: TestClient,
    auth_headers: Callable[..., dict[str, str]],
    db_session: Session,
) -> None:
    auth_headers(username="alice", email="alice@example.com")
    auth_headers(username="bob", email="bob@example.com")

    users = db_session.scalars(select(User).order_by(User.id)).all()
    salts = [get_user_meta(user).salt for user in users]

    assert len(salts) == 2
    assert salts[0] != salts[1]
