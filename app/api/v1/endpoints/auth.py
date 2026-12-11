"""
Authentication API Endpoints.
"""
from types import SimpleNamespace
from fastapi import APIRouter, status

from app.api.deps import DatabaseSession, CurrentUser
from app.db.d1 import D1Database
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
async def signup(
    user_in: UserCreate,
    db: D1Database = DatabaseSession
) -> UserResponse:
    user = await auth_service.signup(db, user_in)
    return UserResponse.model_validate(user)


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
async def signin(
    credentials: UserLogin,
    db: D1Database = DatabaseSession
) -> Token:
    access_token, user = await auth_service.signin(db, credentials)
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
async def get_me(
    current_user: SimpleNamespace = CurrentUser
) -> UserResponse:
    return UserResponse.model_validate(current_user)
