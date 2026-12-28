from pydantic import BaseModel, EmailStr


class UserCreate(BaseModel):
    username: str
    email: EmailStr
    password: str


class UserResponse(BaseModel):
    id: int
    username: str
    email: EmailStr
    model_config = {"from_attributes": True}


class ResponseToken(BaseModel):
    access_token: str
    token_type: str


class MFAChallenge(BaseModel):
    mfa_required: bool
    challenge_token: str
    token_type: str


class MFAVerifyRequest(BaseModel):
    challenge_token: str
    code: str
