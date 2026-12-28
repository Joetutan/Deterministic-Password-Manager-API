from datetime import UTC, datetime, timedelta
from enum import StrEnum

import jwt
from pwdlib import PasswordHash

from app.config.env_settings import settings

password_hash = PasswordHash.recommended()


MFA_CHALLENGE_EXPIRE_MINUTES = 5
AUTH_SCHEME = "bearer"


class TokenType(StrEnum):
    ACCESS = "access"
    MFA_CHALLENGE = "mfa_challenge"


class SecurityControl:
    def hash_password(self, password: str) -> str:
        return password_hash.hash(password)

    def verify_password(self, password: str, hashed_password: str) -> bool:
        return password_hash.verify(password, hashed_password)

    def _create_token(self, user_id: int, token_type: str, expires_minutes: int) -> str:
        expires_at = datetime.now(UTC) + timedelta(minutes=expires_minutes)
        payload = {"sub": str(user_id), "exp": expires_at, "type": token_type}
        return jwt.encode(payload, settings.jwt_secret, algorithm=settings.jwt_algorithm)

    def create_access_token(self, user_id: int) -> str:
        return self._create_token(
            user_id,
            TokenType.ACCESS,
            settings.jwt_access_token_expire_minutes,
        )

    def create_mfa_challenge_token(self, user_id: int) -> str:
        return self._create_token(
            user_id,
            TokenType.MFA_CHALLENGE,
            MFA_CHALLENGE_EXPIRE_MINUTES,
        )

    def _decode_token(self, token: str, expected_type: str) -> str:
        payload = jwt.decode(token, settings.jwt_secret, algorithms=[settings.jwt_algorithm])

        if payload.get("type") != expected_type:
            raise jwt.InvalidTokenError("Unexpected token type")

        subject = payload.get("sub")

        if not isinstance(subject, str):
            raise jwt.InvalidTokenError("Missing subject")

        return subject

    def verify_access_token(self, token: str) -> str:
        return self._decode_token(token, TokenType.ACCESS)

    def verify_mfa_challenge_token(self, token: str) -> str:
        return self._decode_token(token, TokenType.MFA_CHALLENGE)


security = SecurityControl()
