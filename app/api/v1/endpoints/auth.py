"""
Authentication API Endpoints.

Handles user signup, credential signin (issuing JWT access tokens),
and current profile introspection (/me).
"""
from fastapi import APIRouter, status
from sqlalchemy.orm import Session

from app.api.deps import DatabaseSession, CurrentUser
from app.models.user import User
from app.schemas.user import UserCreate, UserLogin, UserResponse
from app.schemas.token import Token
from app.services.auth_service import auth_service

router = APIRouter(prefix="/auth", tags=["User Authentication"])


@router.post(
    "/signup",
    response_model=UserResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Register a new user",
    description="Accepts full name, unique email, and password to create a new user account."
)
def signup(
    user_in: UserCreate,
    db: Session = DatabaseSession
) -> UserResponse:
    """
    Register a new user account with hashed password credentials.
    """
    user = auth_service.signup(db, user_in)
    return user


@router.post(
    "/signin",
    response_model=Token,
    summary="Authenticate and obtain access token",
    description="Validates email and password credentials, returning a signed JWT bearer token and user details."
)
@router.post(
    "/login",
    response_model=Token,
    summary="Authenticate user credentials (alias)",
    description="Validates email and password credentials, returning a signed JWT bearer token and user details."
)
def signin(
    credentials: UserLogin,
    db: Session = DatabaseSession
) -> Token:
    """
    Authenticate user credentials and issue an access token.
    """
    access_token, user = auth_service.signin(db, credentials)
    return Token(
        access_token=access_token,
        token_type="bearer",
        user=UserResponse.model_validate(user)
    )


@router.get(
    "/me",
    response_model=UserResponse,
    summary="Get current authenticated user profile",
    description="Returns the profile metadata of the currently signed-in user via Bearer token."
)
def get_me(
    current_user: User = CurrentUser
) -> UserResponse:
    """
    Return currently authenticated user session details.
    """
    return current_user
