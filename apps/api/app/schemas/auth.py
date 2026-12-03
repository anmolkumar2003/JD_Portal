from typing import Literal

from pydantic import BaseModel, Field

from app.schemas.email import PortalEmail
from app.schemas.user import UserOut


class LoginRequest(BaseModel):
    email: PortalEmail
    password: str = Field(min_length=1, max_length=128)


class TokenResponse(BaseModel):
    access_token: str
    token_type: Literal["bearer"] = "bearer"  # noqa: S105
    expires_in: int
    user: UserOut


class ForgotPasswordRequest(BaseModel):
    email: PortalEmail


class ResetPasswordRequest(BaseModel):
    token: str = Field(min_length=1)
    new_password: str = Field(min_length=1, max_length=128)


class ChangePasswordRequest(BaseModel):
    current_password: str = Field(min_length=1, max_length=128)
    new_password: str = Field(min_length=1, max_length=128)


class MessageResponse(BaseModel):
    message: str
