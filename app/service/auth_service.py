from fastapi import HTTPException, status
import pyotp
from app.api.auth_dependencies import (
    gen_user_meta,
    generate_totp_uri,
    get_otp_secret,
    verify_totp,
)
from app.config.auth_security import security
from app.models.user_model import User
from app.repository.user_repository import UserRepository


class AuthService:

    def __init__(self, user_repository: UserRepository):
        self.user_repository = user_repository

    def register(self, username: str, email:str, password:str) -> User:
            
        existing_user = self.user_repository.get_by_email(email)
        if existing_user:
            raise HTTPException(status_code=status.HTTP_409_CONFLICT,detail="Email already registered")
        
        password_hash = security.hash_password(password)
        user_meta = gen_user_meta()
        return self.user_repository.create(username=username, email=email, password_hash=password_hash, meta=user_meta)

    def login(self, email: str, password: str) -> str:
        user = self.user_repository.get_by_email(email)

        if user is None:
            raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid email")
        
        if not security.verify_password(password, user.password_hash):
            raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid password")

        if not user.totp_secret:
            raise HTTPException(status_code=status.HTTP_403_FORBIDDEN , detail="MFA enrollment required")

        return security.create_access_token(user.id)

    def get_user(self, email:str)->User:
        return self.user_repository.get_by_email(email=email)

    def enable_mfa(self, user:User):
        secret = get_otp_secret()
        user =  self.user_repository.enable_mfa(user, secret)

        return generate_totp_uri(secret=user.totp_secret, email=user.email)

    def verify_mfa(self, code:str, email:str):
        user =  self.user_repository.get_by_email(email=email)
        if not user.totp_secret:
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="MFA not activated")
        totp = pyotp.TOTP(user.totp_secret)

        if not totp.verify(code):
            raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED,detail="Invalid TOTP token")

        return {
            "message": "TOTP token verified successfully"
        }