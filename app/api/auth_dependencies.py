import json
from typing import Annotated

import jwt
import pyotp
from fastapi import Depends, HTTPException, status
from fastapi.security import OAuth2PasswordBearer
from sqlalchemy.orm import Session

from app.config.auth_security import security
from app.config.database import get_db
from app.models.meta_data_model import AccountMeta
from app.models.user_model import User, UserRole
from app.repository.user_repository import UserRepository

oauth2_schema = OAuth2PasswordBearer(tokenUrl="/api/v1/auth/login")


def get_user_repository(db: Annotated[Session, Depends(get_db)]) -> UserRepository:
    return UserRepository(db)


def get_current_user(
    token: Annotated[str, Depends(oauth2_schema)],
    db: Annotated[Session, Depends(get_db)],
) -> User:

    credentials_exception = HTTPException(
        status_code=status.HTTP_401_UNAUTHORIZED,
        detail="Could not validate credentials",
        headers={"WWW-Authenticate": "Bearer"},
    )

    try:
        subject = security.verify_access_token(token)

        if subject is None:
            raise credentials_exception

        user_id = int(subject)

    except (jwt.InvalidTokenError, ValueError, TypeError) as exc:
        raise credentials_exception from exc

    repository = UserRepository(db)

    user = repository.get_by_id(user_id)

    if user is None:
        raise credentials_exception

    return user


def require_premium(user: Annotated[User, Depends(get_current_user)]) -> User:
    if user.role != UserRole.PREMIUM:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Premium subscription required",
        )
    return user


def gen_user_meta():
    meta = AccountMeta()
    data = json.dumps(meta.to_dict(), indent=4).encode("utf-8")
    return data


def get_user_meta(user: User):
    data = user.meta
    payload = json.loads(data.decode("utf-8"))
    meta = AccountMeta()
    return meta.from_dict(payload=payload)


def get_otp_secret() -> str:
    return pyotp.random_base32()


def generate_totp_uri(secret: str, email: str):
    totp_uri = pyotp.totp.TOTP(secret).provisioning_uri(name=email, issuer_name="VaultAppName")
    return {"totp_uri": totp_uri, "secret_numbers": pyotp.TOTP(secret).now()}


def verify_totp(secret: str):
    return pyotp.TOTP(secret)
