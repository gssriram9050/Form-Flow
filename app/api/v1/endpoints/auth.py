"""
Authentication API Endpoints (Email + OTP Verification, Password Reset, Google OAuth, Cookies & Bearer).
"""
import json
import secrets
from types import SimpleNamespace
from typing import Optional
from urllib import error as urllib_error
from urllib import parse as urllib_parse
from urllib import request as urllib_request

from fastapi import APIRouter, Request, Response, status
from fastapi.responses import RedirectResponse
from pydantic import BaseModel, EmailStr, Field

from app.api.deps import CurrentUser, DatabaseSession
from app.core.config import settings
from app.core.errors import AppAPIError
from app.core.security import (
    clear_oauth_cookie,
    clear_session_cookie,
    constant_time_compare,
    create_oauth_state_token,
    decode_oauth_state_token,
    generate_pkce_pair,
    set_oauth_cookie,
    set_session_cookie,
)
from app.db.d1 import D1Database
from app.schemas.token import Token
from app.schemas.user import UserCreate, UserLogin, UserResponse
from app.services.auth_service import auth_service
from app.services.email_service import EmailRuntimeConfig

router = APIRouter(prefix="/auth", tags=["User Authentication"])


class SignupOTPRequest(BaseModel):
    email: EmailStr
    password: str = Field(..., max_length=100)
    full_name: Optional[str] = Field(None, max_length=150)


class SignupOTPVerify(BaseModel):
    email: EmailStr
    otp_code: str = Field(..., max_length=16)


class ForgotPasswordRequest(BaseModel):
    email: EmailStr


class VerifyResetOTPRequest(BaseModel):
    email: EmailStr
    otp_code: str = Field(..., max_length=16)


class ResetPasswordRequest(BaseModel):
    reset_token: str = Field(..., min_length=10)
    new_password: str = Field(..., max_length=100)


async def _http_call(
    url: str,
    method: str = "GET",
    headers: Optional[dict] = None,
    body: Optional[str] = None,
):
    req_headers = dict(headers or {})
    try:
        from workers import fetch as worker_fetch

        kwargs = {"method": method, "headers": req_headers}
        if body is not None:
            kwargs["body"] = body
        resp = await worker_fetch(url, **kwargs)
        return int(resp.status), await resp.text()
    except ImportError:
        data_bytes = body.encode("utf-8") if body is not None else None
        req = urllib_request.Request(url, data=data_bytes, headers=req_headers, method=method)
        try:
            with urllib_request.urlopen(req, timeout=15) as r:
                return int(r.status), r.read().decode("utf-8", errors="replace")
        except urllib_error.HTTPError as e:
            return int(e.code), e.read().decode("utf-8", errors="replace")


@router.post(
    "/signup",
    response_model=UserResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Register a new user (requires OTP verification)",
    description="Use /auth/signup/request-otp and /auth/signup/verify-otp to verify your email address.",
)
async def signup(user_in: UserCreate) -> UserResponse:
    raise AppAPIError(
        status_code=400,
        code="email_verification_required",
        message="Please verify your email address with a 6-digit code to complete registration.",
    )


@router.post(
    "/signup/request-otp",
    summary="Request 6-digit signup verification code",
    description="Validates password strength, applies rate limits and cooldown, and sends a 6-digit verification code via Resend.",
)
async def request_signup_otp(
    payload: SignupOTPRequest,
    request: Request,
    db: D1Database = DatabaseSession,
) -> dict:
    email_cfg = EmailRuntimeConfig.from_settings()
    await auth_service.request_signup_otp(
        db=db,
        request=request,
        email=payload.email,
        password=payload.password,
        full_name=payload.full_name,
        email_cfg=email_cfg,
    )
    return {
        "ok": True,
        "message": "We sent a 6-digit verification code to your email address.",
        "cooldown_seconds": 60,
    }


@router.post(
    "/signup/verify-otp",
    summary="Verify 6-digit signup code and create account",
    description="Verifies the OTP, creates the verified user account, sets a signed HttpOnly session cookie, and sends a welcome email.",
)
async def verify_signup_otp(
    payload: SignupOTPVerify,
    request: Request,
    response: Response,
    db: D1Database = DatabaseSession,
) -> dict:
    email_cfg = EmailRuntimeConfig.from_settings()
    access_token, user = await auth_service.verify_signup_otp(
        db=db,
        request=request,
        email=payload.email,
        otp_code=payload.otp_code,
        email_cfg=email_cfg,
    )
    set_session_cookie(response, access_token)
    return {
        "ok": True,
        "access_token": access_token,
        "token_type": "bearer",
        "user": UserResponse.model_validate(user).model_dump(mode="json"),
    }


@router.post(
    "/forgot-password",
    summary="Request password reset verification code",
    description="Sends a 6-digit reset OTP if an active account matches without leaking account existence.",
)
async def forgot_password(
    payload: ForgotPasswordRequest,
    request: Request,
    db: D1Database = DatabaseSession,
) -> dict:
    email_cfg = EmailRuntimeConfig.from_settings()
    await auth_service.request_reset_otp(
        db=db,
        request=request,
        email=payload.email,
        email_cfg=email_cfg,
    )
    return {
        "ok": True,
        "message": "If an account exists for that email address, we sent a 6-digit password reset code.",
        "cooldown_seconds": 60,
    }


@router.post(
    "/verify-reset-otp",
    summary="Verify password reset OTP and obtain single-use reset token",
)
async def verify_reset_otp(
    payload: VerifyResetOTPRequest,
    request: Request,
    db: D1Database = DatabaseSession,
) -> dict:
    reset_token = await auth_service.verify_reset_otp(
        db=db,
        request=request,
        email=payload.email,
        otp_code=payload.otp_code,
    )
    return {
        "ok": True,
        "reset_token": reset_token,
    }


@router.post(
    "/reset-password",
    summary="Complete password reset using single-use reset token",
    description="Updates password with PBKDF2-SHA256, increments session_version, issues fresh session cookie, and sends a security alert.",
)
async def reset_password(
    payload: ResetPasswordRequest,
    response: Response,
    db: D1Database = DatabaseSession,
) -> dict:
    email_cfg = EmailRuntimeConfig.from_settings()
    access_token, user = await auth_service.reset_password(
        db=db,
        reset_token=payload.reset_token,
        new_password=payload.new_password,
        email_cfg=email_cfg,
    )
    set_session_cookie(response, access_token)
    return {
        "ok": True,
        "access_token": access_token,
        "token_type": "bearer",
        "user": UserResponse.model_validate(user).model_dump(mode="json"),
    }


@router.post(
    "/signin",
    response_model=Token,
    summary="Authenticate and obtain access session",
    description="Validates email and password credentials, sets HttpOnly session cookie, and returns JWT + user details.",
)
@router.post(
    "/login",
    response_model=Token,
    summary="Authenticate user credentials (alias)",
)
async def signin(
    credentials: UserLogin,
    request: Request,
    response: Response,
    db: D1Database = DatabaseSession,
) -> Token:
    access_token, user = await auth_service.signin(db, credentials, request=request)
    set_session_cookie(response, access_token)
    return Token(
        access_token=access_token,
        token_type="bearer",
        user=UserResponse.model_validate(user),
    )


@router.post(
    "/logout",
    summary="Sign out and clear session cookie",
)
async def logout(response: Response) -> dict:
    clear_session_cookie(response)
    return {"ok": True, "message": "Signed out."}


@router.get(
    "/google",
    summary="Start Google OAuth Sign-In (PKCE S256)",
    include_in_schema=False,
)
async def google_login_start() -> RedirectResponse:
    client_id = settings.GOOGLE_CLIENT_ID
    client_secret = settings.GOOGLE_CLIENT_SECRET
    if not client_id or not client_secret:
        raise AppAPIError(
            status_code=503,
            code="google_oauth_not_configured",
            message="Google Sign-In is not configured yet. Please sign in with email and password.",
        )

    state = secrets.token_urlsafe(24)
    code_verifier, code_challenge = generate_pkce_pair()
    redirect_uri = f"{settings.APP_BASE_URL}/api/auth/google/callback"
    params = urllib_parse.urlencode(
        {
            "client_id": client_id,
            "redirect_uri": redirect_uri,
            "response_type": "code",
            "scope": "openid email profile",
            "state": state,
            "code_challenge": code_challenge,
            "code_challenge_method": "S256",
            "prompt": "select_account",
        }
    )
    auth_url = f"{settings.GOOGLE_AUTH_URL}?{params}"
    redirect_resp = RedirectResponse(url=auth_url, status_code=status.HTTP_302_FOUND)
    set_oauth_cookie(redirect_resp, create_oauth_state_token(state, code_verifier))
    return redirect_resp


@router.get(
    "/google/callback",
    summary="Handle Google OAuth callback",
    include_in_schema=False,
)
async def google_login_callback(
    request: Request,
    code: Optional[str] = None,
    state: Optional[str] = None,
    error: Optional[str] = None,
    db: D1Database = DatabaseSession,
) -> RedirectResponse:
    if error:
        err_msg = urllib_parse.quote("Google sign-in was cancelled.")
        resp = RedirectResponse(url=f"/app?auth_error={err_msg}", status_code=status.HTTP_302_FOUND)
        clear_oauth_cookie(resp)
        return resp

    oauth_cookie = request.cookies.get(settings.OAUTH_COOKIE_NAME)
    oauth_payload = decode_oauth_state_token(oauth_cookie) if oauth_cookie else None
    if (
        not code
        or not state
        or not oauth_payload
        or not constant_time_compare(state, oauth_payload.get("state"))
    ):
        raise AppAPIError(
            status_code=400,
            code="invalid_oauth_state",
            message="Your Google sign-in session expired or could not be verified. Please try again.",
        )

    redirect_uri = f"{settings.APP_BASE_URL}/api/auth/google/callback"
    token_body = urllib_parse.urlencode(
        {
            "client_id": settings.GOOGLE_CLIENT_ID,
            "client_secret": settings.GOOGLE_CLIENT_SECRET,
            "code": code,
            "code_verifier": oauth_payload["code_verifier"],
            "grant_type": "authorization_code",
            "redirect_uri": redirect_uri,
        }
    )
    token_status, token_text = await _http_call(
        settings.GOOGLE_TOKEN_URL,
        method="POST",
        headers={"Content-Type": "application/x-www-form-urlencoded"},
        body=token_body,
    )
    if token_status >= 400:
        err_msg = urllib_parse.quote("Google sign-in failed while exchanging authorization code.")
        resp = RedirectResponse(url=f"/app?auth_error={err_msg}", status_code=status.HTTP_302_FOUND)
        clear_oauth_cookie(resp)
        return resp

    try:
        token_data = json.loads(token_text)
        google_access_token = token_data.get("access_token")
    except Exception:
        google_access_token = None

    if not google_access_token:
        err_msg = urllib_parse.quote("Google did not return a valid sign-in token.")
        resp = RedirectResponse(url=f"/app?auth_error={err_msg}", status_code=status.HTTP_302_FOUND)
        clear_oauth_cookie(resp)
        return resp

    info_status, info_text = await _http_call(
        settings.GOOGLE_USERINFO_URL,
        method="GET",
        headers={"Authorization": f"Bearer {google_access_token}"},
    )
    if info_status >= 400:
        err_msg = urllib_parse.quote("Could not read your verified Google profile.")
        resp = RedirectResponse(url=f"/app?auth_error={err_msg}", status_code=status.HTTP_302_FOUND)
        clear_oauth_cookie(resp)
        return resp

    try:
        userinfo = json.loads(info_text)
    except Exception:
        userinfo = {}

    google_sub = str(userinfo.get("sub") or "").strip()
    email = str(userinfo.get("email") or "").strip().lower()
    email_verified = userinfo.get("email_verified")
    if not google_sub or not email or email_verified not in (True, "true", 1):
        err_msg = urllib_parse.quote("Google account must have a verified email address.")
        resp = RedirectResponse(url=f"/app?auth_error={err_msg}", status_code=status.HTTP_302_FOUND)
        clear_oauth_cookie(resp)
        return resp

    raw_name = userinfo.get("name")
    full_name = str(raw_name).strip()[:150] if raw_name else None
    raw_pic = str(userinfo.get("picture") or "").strip()
    avatar_url = raw_pic if (raw_pic.startswith("https://") or raw_pic.startswith("http://127.0.0.1")) else None

    email_cfg = EmailRuntimeConfig.from_settings()
    session_token, _ = await auth_service.upsert_google_user(
        db=db,
        google_sub=google_sub,
        email=email,
        full_name=full_name,
        avatar_url=avatar_url,
        email_cfg=email_cfg,
    )

    resp = RedirectResponse(url="/app", status_code=status.HTTP_302_FOUND)
    clear_oauth_cookie(resp)
    set_session_cookie(resp, session_token)
    return resp


@router.get(
    "/me",
    response_model=UserResponse,
    summary="Get current authenticated user profile",
    description="Returns the profile metadata of the currently signed-in user via session cookie or Bearer token.",
)
async def get_me(current_user: SimpleNamespace = CurrentUser) -> UserResponse:
    return UserResponse.model_validate(current_user)
