from datetime import UTC, datetime, timedelta

import jwt
import pyotp
from fastapi import HTTPException, status

from app.api.auth_dependencies import (
    gen_user_meta,
    generate_totp_uri,
    get_otp_secret,
)
from app.config.auth_security import AUTH_SCHEME, security
from app.models.user_model import User
from app.repository.user_repository import UserRepository
from app.schemas.auth_schema import MFAChallenge, ResponseToken, UserResponse

MAX_TOTP_ATTEMPTS = 5
TOTP_LOCKOUT_MINUTES = 5


class AuthService:
    def __init__(self, user_repository: UserRepository):
        self.user_repository = user_repository

    def register(self, username: str, email: str, password: str) -> UserResponse:

        existing_user = self.user_repository.get_by_email(email)
        if existing_user:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT, detail="Email already registered"
            )

        password_hash = security.hash_password(password)
        user_meta = gen_user_meta()
        user = self.user_repository.create(
            username=username, email=email, password_hash=password_hash, meta=user_meta
        )
        return UserResponse.model_validate(user)

    def login(self, email: str, password: str) -> ResponseToken | MFAChallenge:
        user = self.user_repository.get_by_email(email)

        if user is None:
            raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid email")

        if not security.verify_password(password, user.password_hash):
            raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid password")

        if not user.totp_secret:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN, detail="MFA enrollment required"
            )

        return MFAChallenge(
            mfa_required=True,
            challenge_token=security.create_mfa_challenge_token(user.id),
            token_type=AUTH_SCHEME,
        )

    def get_user(self, email: str) -> User:
        user = self.user_repository.get_by_email(email=email)
        if user is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="User not found")
        return user

    def enable_mfa(self, user: User):
        secret = get_otp_secret()
        user = self.user_repository.enable_mfa(user, secret)
        return generate_totp_uri(secret=secret, email=user.email)

    def verify_mfa(
        self,
        challenge_token: str,
        code: str,
    ) -> ResponseToken:

        try:
            user_id = int(security.verify_mfa_challenge_token(challenge_token))

        except (jwt.InvalidTokenError, ValueError, TypeError) as exc:
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Invalid or expired challenge token",
            ) from exc

        user = self.user_repository.get_by_id(user_id)

        if user is None:
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Invalid or expired challenge token",
            )

        if not user.totp_secret:
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="MFA not activated")

        now = datetime.now(UTC)
        if user.totp_locked_until and user.totp_locked_until > now:
            raise HTTPException(
                status_code=status.HTTP_429_TOO_MANY_REQUESTS,
                detail="Too many TOTP attempts. Try again later.",
            )

        totp = pyotp.TOTP(user.totp_secret)

        if not totp.verify(code, valid_window=1):
            user.totp_failed_attempts += 1
            if user.totp_failed_attempts >= MAX_TOTP_ATTEMPTS:
                user.totp_locked_until = now + timedelta(minutes=TOTP_LOCKOUT_MINUTES)
                user.totp_failed_attempts = 0
            self.user_repository.save(user)
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid TOTP token"
            )
        user.totp_failed_attempts = 0
        user.totp_locked_until = None
        self.user_repository.save(user)
        return ResponseToken(
            access_token=security.create_access_token(user.id), token_type=AUTH_SCHEME
        )
