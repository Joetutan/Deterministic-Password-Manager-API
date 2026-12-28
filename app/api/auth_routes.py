from typing import Annotated

from fastapi import APIRouter, Depends, status
from fastapi.security import OAuth2PasswordRequestForm

from app.api.auth_dependencies import get_current_user, get_user_repository
from app.models.user_model import User
from app.repository.user_repository import UserRepository
from app.schemas.auth_schema import (
    MFAChallenge,
    MFAVerifyRequest,
    ResponseToken,
    UserCreate,
    UserResponse,
)
from app.service.auth_service import AuthService

router = APIRouter(prefix="/api/v1/auth", tags=["authentication"])


def get_auth_service(
    repository: Annotated[UserRepository, Depends(get_user_repository)],
) -> AuthService:
    return AuthService(repository)


@router.post("/register", response_model=UserResponse, status_code=status.HTTP_201_CREATED)
def register(
    data: UserCreate, service: Annotated[AuthService, Depends(get_auth_service)]
) -> UserResponse:
    return service.register(username=data.username, email=data.email, password=data.password)


@router.post("/login", response_model=ResponseToken | MFAChallenge)
def login(
    form_data: Annotated[OAuth2PasswordRequestForm, Depends()],
    service: Annotated[AuthService, Depends(get_auth_service)],
) -> ResponseToken | MFAChallenge:
    return service.login(email=form_data.username, password=form_data.password)


@router.post("/enable-mfa")
def enable_mfa(
    current_user: Annotated[User, Depends(get_current_user)],
    service: Annotated[AuthService, Depends(get_auth_service)],
):
    return service.enable_mfa(user=current_user)


@router.post("/verify-totp", response_model=ResponseToken)
def verify_totp(
    payload: MFAVerifyRequest, service: Annotated[AuthService, Depends(get_auth_service)]
):
    return service.verify_mfa(challenge_token=payload.challenge_token, code=payload.code)


@router.get("/me", response_model=UserResponse)
def get_me(current_user: Annotated[User, Depends(get_current_user)]):
    return UserResponse.model_validate(current_user)
