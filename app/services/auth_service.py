"""
Authentication and User Service (Neon PostgreSQL async implementation).
"""
import json
import secrets
import uuid
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from typing import Optional, Tuple, Union
from fastapi import Request

from app.core.errors import AppAPIError
from app.core.rate_limit import check_rate_limit, get_client_ip
from app.core.security import (
    constant_time_compare,
    create_access_token,
    create_reset_token,
    decode_reset_token,
    generate_otp_code,
    hash_password,
    hash_sha256_hex,
    validate_password_strength,
    verify_password,
)
from app.db.postgres import PostgresDatabase, parse_dt, parse_json, user_from_row, utcnow
from app.schemas.user import UserLogin
from app.services.email_service import (
    EmailRuntimeConfig,
    build_password_changed_email,
    build_reset_otp_email,
    build_signin_alert_email,
    build_signup_otp_email,
    build_welcome_email,
    schedule_background_email,
    send_critical_email,
)

OTP_EXPIRY_MINUTES = 10
OTP_MAX_ATTEMPTS = 5
OTP_RESEND_COOLDOWN_SECONDS = 60
OTP_WINDOW_SECONDS = 15 * 60
OTP_MAX_EMAIL_PER_WINDOW = 3
OTP_MAX_IP_PER_WINDOW = 10


class AuthService:
    """Service layer managing verified email/OTP accounts, Google Sign-In, and sessions."""

    @staticmethod
    async def get_user_by_email(db: PostgresDatabase, email: str) -> Optional[SimpleNamespace]:
        normalized_email = email.strip().lower()
        row = await db.fetch_one(
            "SELECT * FROM users WHERE email = ? LIMIT 1",
            normalized_email,
        )
        return user_from_row(row) if row else None

    @staticmethod
    async def get_user_by_google_sub(db: PostgresDatabase, google_sub: str) -> Optional[SimpleNamespace]:
        row = await db.fetch_one(
            "SELECT * FROM users WHERE google_sub = ? LIMIT 1",
            google_sub.strip(),
        )
        return user_from_row(row) if row else None

    @staticmethod
    async def get_user_by_id(db: PostgresDatabase, user_id: Union[str, uuid.UUID]) -> Optional[SimpleNamespace]:
        if isinstance(user_id, str):
            try:
                user_id = uuid.UUID(user_id)
            except ValueError:
                return None
        row = await db.fetch_one(
            "SELECT * FROM users WHERE id = ? LIMIT 1",
            str(user_id),
        )
        return user_from_row(row) if row else None

    @staticmethod
    async def signin(
        db: PostgresDatabase,
        credentials: UserLogin,
        request: Optional[Request] = None,
        email_cfg: Optional[EmailRuntimeConfig] = None,
    ) -> Tuple[str, SimpleNamespace]:
        normalized_email = credentials.email.strip().lower()
        client_ip = get_client_ip(request) if request is not None else "Unavailable"
        if request is not None:
            ip_ok, ip_retry = await check_rate_limit(
                db, f"signin_ip:{client_ip}", 20, OTP_WINDOW_SECONDS
            )
            if not ip_ok:
                raise AppAPIError(
                    status_code=429,
                    code="rate_limit_exceeded",
                    message="Too many sign-in attempts from your network. Please try again later.",
                    retry_after=ip_retry,
                )

        fail_key = f"signin_fail:{normalized_email}"
        fail_row = await db.fetch_one(
            "SELECT count, window_start FROM rate_limits WHERE key = ? LIMIT 1",
            fail_key,
        )
        if fail_row:
            win_start = parse_dt(fail_row.get("window_start"))
            if (
                win_start is not None
                and (datetime.now(timezone.utc) - win_start).total_seconds() < OTP_WINDOW_SECONDS
                and int(fail_row.get("count") or 0) >= 10
            ):
                retry_s = max(1, int(OTP_WINDOW_SECONDS - (datetime.now(timezone.utc) - win_start).total_seconds()))
                raise AppAPIError(
                    status_code=429,
                    code="too_many_login_attempts",
                    message="Too many failed sign-in attempts. Please wait a few minutes or reset your password.",
                    retry_after=retry_s,
                )

        user = await AuthService.get_user_by_email(db, normalized_email)

        if not user:
            await check_rate_limit(db, fail_key, 10, OTP_WINDOW_SECONDS)
            raise AppAPIError(
                status_code=401,
                code="invalid_credentials",
                message="Invalid email or password.",
            )

        if not user.hashed_password:
            raise AppAPIError(
                status_code=401,
                code="google_signin_required",
                message="This account uses Google Sign-In. Continue with Google or reset your password.",
            )

        if not await verify_password(credentials.password, user.hashed_password):
            await check_rate_limit(db, fail_key, 10, OTP_WINDOW_SECONDS)
            raise AppAPIError(
                status_code=401,
                code="invalid_credentials",
                message="Invalid email or password.",
            )

        if not user.is_active:
            raise AppAPIError(
                status_code=403,
                code="account_deactivated",
                message="Your account is deactivated. Please contact support.",
            )

        now_dt = utcnow()
        await db.batch(
            [
                ("DELETE FROM rate_limits WHERE key = ?", (fail_key,)),
                ("UPDATE users SET last_login = ?, updated_at = ? WHERE id = ?", (now_dt, now_dt, str(user.id))),
            ]
        )
        updated_user = await AuthService.get_user_by_id(db, user.id)
        final_user = updated_user or user
        cfg = email_cfg or EmailRuntimeConfig.from_settings()
        sa_sub, sa_html, sa_txt = build_signin_alert_email(
            cfg,
            final_user.full_name,
            signin_method="Email & Password",
            ip_address=client_ip,
            signed_in_at_iso=now_dt.isoformat(),
        )
        schedule_background_email(
            send_critical_email(cfg, final_user.email, sa_sub, sa_html, sa_txt)
        )
        access_token = create_access_token(
            subject=str(final_user.id),
            session_version=final_user.session_version,
        )
        return access_token, final_user

    @staticmethod
    async def request_signup_otp(
        db: PostgresDatabase,
        request: Request,
        email: str,
        password: str,
        full_name: Optional[str],
        email_cfg: EmailRuntimeConfig,
    ) -> None:
        normalized_email = email.strip().lower()
        pwd_err = validate_password_strength(password)
        if pwd_err:
            raise AppAPIError(status_code=400, code="weak_password", message=pwd_err)

        client_ip = get_client_ip(request)
        ip_ok, ip_retry = await check_rate_limit(
            db, f"signup_otp_ip:{client_ip}", OTP_MAX_IP_PER_WINDOW, OTP_WINDOW_SECONDS
        )
        if not ip_ok:
            raise AppAPIError(
                status_code=429,
                code="rate_limit_exceeded",
                message="Too many verification requests from your network. Please try again later.",
                retry_after=ip_retry,
            )

        existing_user = await AuthService.get_user_by_email(db, normalized_email)
        if existing_user:
            raise AppAPIError(
                status_code=409,
                code="email_already_registered",
                message="An account with this email already exists. Try signing in instead.",
            )

        now = utcnow()
        latest_row = await db.fetch_one(
            """
            SELECT id, last_sent_at FROM otp_verifications
            WHERE email = ? AND purpose = 'signup' AND used_at IS NULL
            ORDER BY created_at DESC LIMIT 1
            """,
            normalized_email,
        )
        if latest_row and latest_row.get("last_sent_at"):
            last_sent = parse_dt(latest_row["last_sent_at"])
            if last_sent is not None:
                since_last = (now - last_sent).total_seconds()
                if since_last < OTP_RESEND_COOLDOWN_SECONDS:
                    wait_s = max(1, int(OTP_RESEND_COOLDOWN_SECONDS - since_last))
                    raise AppAPIError(
                        status_code=429,
                        code="otp_cooldown",
                        message=f"Please wait {wait_s} seconds before requesting another verification code.",
                        retry_after=wait_s,
                    )

        email_ok, email_retry = await check_rate_limit(
            db, f"signup_otp_email:{normalized_email}", OTP_MAX_EMAIL_PER_WINDOW, OTP_WINDOW_SECONDS
        )
        if not email_ok:
            raise AppAPIError(
                status_code=429,
                code="rate_limit_exceeded",
                message="Too many verification codes sent to this email. Please wait before trying again.",
                retry_after=email_retry,
            )

        code = generate_otp_code()
        code_hash = hash_sha256_hex(code)
        hashed_pwd = await hash_password(password)
        clean_name = full_name.strip() if full_name and full_name.strip() else None
        payload_json = json.dumps({"full_name": clean_name, "hashed_password": hashed_pwd})
        otp_id = str(uuid.uuid4())
        expires_at = now + timedelta(minutes=OTP_EXPIRY_MINUTES)

        await db.batch(
            [
                (
                    "UPDATE otp_verifications SET used_at = ? WHERE email = ? AND purpose = 'signup' AND used_at IS NULL",
                    (now, normalized_email),
                ),
                (
                    """
                    INSERT INTO otp_verifications (
                        id, email, purpose, code_hash, payload_json, attempts,
                        resend_count, last_sent_at, expires_at, used_at, created_at
                    ) VALUES (?, ?, 'signup', ?, ?, 0, 0, ?, ?, NULL, ?)
                    """,
                    (otp_id, normalized_email, code_hash, payload_json, now, expires_at, now),
                ),
            ]
        )

        subject, html_body, text_body = build_signup_otp_email(email_cfg, clean_name, code)
        try:
            await send_critical_email(email_cfg, normalized_email, subject, html_body, text_body)
        except AppAPIError:
            await db.execute("UPDATE otp_verifications SET used_at = ? WHERE id = ?", utcnow(), otp_id)
            raise

    @staticmethod
    async def verify_signup_otp(
        db: PostgresDatabase,
        request: Request,
        email: str,
        otp_code: str,
        email_cfg: EmailRuntimeConfig,
    ) -> Tuple[str, SimpleNamespace]:
        normalized_email = email.strip().lower()
        clean_code = otp_code.strip()

        client_ip = get_client_ip(request)
        ip_ok, ip_retry = await check_rate_limit(
            db, f"verify_otp_ip:{client_ip}", 25, OTP_WINDOW_SECONDS
        )
        if not ip_ok:
            raise AppAPIError(
                status_code=429,
                code="rate_limit_exceeded",
                message="Too many verification attempts. Please wait a few minutes.",
                retry_after=ip_retry,
            )

        row = await db.fetch_one(
            """
            SELECT * FROM otp_verifications
            WHERE email = ? AND purpose = 'signup' AND used_at IS NULL
            ORDER BY created_at DESC LIMIT 1
            """,
            normalized_email,
        )
        if not row:
            raise AppAPIError(
                status_code=400,
                code="otp_not_found",
                message="No active verification code was found. Please request a new code.",
            )

        now = utcnow()
        expires_at = parse_dt(row.get("expires_at"))
        if expires_at is None or now > expires_at:
            raise AppAPIError(
                status_code=400,
                code="otp_expired",
                message="That verification code has expired. Please request a new code.",
            )

        attempts = int(row.get("attempts") or 0)
        if attempts >= OTP_MAX_ATTEMPTS:
            raise AppAPIError(
                status_code=429,
                code="otp_max_attempts",
                message="Too many incorrect code attempts. Please request a new verification code.",
            )

        candidate_hash = hash_sha256_hex(clean_code)
        if not constant_time_compare(candidate_hash, row["code_hash"]):
            new_attempts = attempts + 1
            await db.execute(
                "UPDATE otp_verifications SET attempts = ? WHERE id = ?",
                new_attempts,
                row["id"],
            )
            remaining = max(0, OTP_MAX_ATTEMPTS - new_attempts)
            if remaining == 0:
                raise AppAPIError(
                    status_code=429,
                    code="otp_max_attempts",
                    message="Too many incorrect code attempts. Please request a new verification code.",
                )
            raise AppAPIError(
                status_code=400,
                code="invalid_otp",
                message=f"Incorrect verification code. {remaining} attempt(s) remaining.",
            )

        existing_user = await AuthService.get_user_by_email(db, normalized_email)
        if existing_user:
            raise AppAPIError(
                status_code=409,
                code="email_already_registered",
                message="An account with this email already exists. Try signing in instead.",
            )

        payload = parse_json(row.get("payload_json"), {}) or {}
        hashed_pwd = payload.get("hashed_password")
        clean_name = payload.get("full_name")
        if not hashed_pwd:
            raise AppAPIError(
                status_code=400,
                code="otp_invalid_state",
                message="Verification session could not be completed. Please sign up again.",
            )

        user_id = str(uuid.uuid4())
        await db.batch(
            [
                (
                    "UPDATE otp_verifications SET used_at = ? WHERE id = ? AND used_at IS NULL",
                    (now, row["id"]),
                ),
                (
                    """
                    INSERT INTO users (
                        id, email, hashed_password, full_name, google_sub, avatar_url,
                        auth_provider, email_verified, session_version, is_active, is_admin,
                        last_login, created_at, updated_at
                    ) VALUES (?, ?, ?, ?, NULL, NULL, 'email', TRUE, 1, TRUE, FALSE, ?, ?, ?)
                    """,
                    (user_id, normalized_email, hashed_pwd, clean_name, now, now, now),
                ),
            ]
        )

        created_user = await AuthService.get_user_by_id(db, user_id)
        if not created_user:
            raise AppAPIError(
                status_code=500,
                code="account_creation_failed",
                message="Unable to finish creating your account right now. Please try again.",
            )

        w_sub, w_html, w_txt = build_welcome_email(email_cfg, created_user.full_name, provider="email")
        schedule_background_email(
            send_critical_email(email_cfg, created_user.email, w_sub, w_html, w_txt)
        )

        token = create_access_token(
            subject=str(created_user.id),
            session_version=created_user.session_version,
        )
        return token, created_user

    @staticmethod
    async def request_reset_otp(
        db: PostgresDatabase,
        request: Request,
        email: str,
        email_cfg: EmailRuntimeConfig,
    ) -> None:
        normalized_email = email.strip().lower()
        client_ip = get_client_ip(request)

        ip_ok, ip_retry = await check_rate_limit(
            db, f"reset_otp_ip:{client_ip}", OTP_MAX_IP_PER_WINDOW, OTP_WINDOW_SECONDS
        )
        if not ip_ok:
            raise AppAPIError(
                status_code=429,
                code="rate_limit_exceeded",
                message="Too many password reset requests from your network. Please try again later.",
                retry_after=ip_retry,
            )

        email_ok, email_retry = await check_rate_limit(
            db, f"reset_otp_email:{normalized_email}", OTP_MAX_EMAIL_PER_WINDOW, OTP_WINDOW_SECONDS
        )
        if not email_ok:
            raise AppAPIError(
                status_code=429,
                code="rate_limit_exceeded",
                message="Too many reset requests for this email address. Please wait before trying again.",
                retry_after=email_retry,
            )

        cd_ok, cd_retry = await check_rate_limit(
            db, f"reset_cd:{normalized_email}", 1, OTP_RESEND_COOLDOWN_SECONDS
        )
        if not cd_ok:
            raise AppAPIError(
                status_code=429,
                code="otp_cooldown",
                message=f"Please wait {cd_retry} seconds before requesting another reset code.",
                retry_after=cd_retry,
            )

        user = await AuthService.get_user_by_email(db, normalized_email)
        if not user or not user.is_active:
            return

        now = utcnow()
        code = generate_otp_code()
        code_hash = hash_sha256_hex(code)
        otp_id = str(uuid.uuid4())
        expires_at = now + timedelta(minutes=OTP_EXPIRY_MINUTES)

        await db.batch(
            [
                (
                    "UPDATE otp_verifications SET used_at = ? WHERE email = ? AND purpose = 'reset' AND used_at IS NULL",
                    (now, normalized_email),
                ),
                (
                    """
                    INSERT INTO otp_verifications (
                        id, email, purpose, code_hash, payload_json, attempts,
                        resend_count, last_sent_at, expires_at, used_at, created_at
                    ) VALUES (?, ?, 'reset', ?, NULL, 0, 0, ?, ?, NULL, ?)
                    """,
                    (otp_id, normalized_email, code_hash, now, expires_at, now),
                ),
            ]
        )

        subject, html_body, text_body = build_reset_otp_email(email_cfg, user.full_name, code)
        try:
            await send_critical_email(email_cfg, normalized_email, subject, html_body, text_body)
        except AppAPIError:
            await db.batch(
                [
                    ("UPDATE otp_verifications SET used_at = ? WHERE id = ?", (utcnow(), otp_id)),
                    ("DELETE FROM rate_limits WHERE key = ?", (f"reset_cd:{normalized_email}",)),
                ]
            )
            raise

    @staticmethod
    async def verify_reset_otp(
        db: PostgresDatabase,
        request: Request,
        email: str,
        otp_code: str,
    ) -> str:
        normalized_email = email.strip().lower()
        clean_code = otp_code.strip()

        client_ip = get_client_ip(request)
        ip_ok, ip_retry = await check_rate_limit(
            db, f"verify_otp_ip:{client_ip}", 25, OTP_WINDOW_SECONDS
        )
        if not ip_ok:
            raise AppAPIError(
                status_code=429,
                code="rate_limit_exceeded",
                message="Too many verification attempts. Please wait a few minutes.",
                retry_after=ip_retry,
            )

        row = await db.fetch_one(
            """
            SELECT * FROM otp_verifications
            WHERE email = ? AND purpose = 'reset' AND used_at IS NULL
            ORDER BY created_at DESC LIMIT 1
            """,
            normalized_email,
        )
        if not row:
            raise AppAPIError(
                status_code=400,
                code="invalid_or_expired_otp",
                message="That code is invalid or has expired. Please request a new reset code.",
            )

        now = utcnow()
        expires_at = parse_dt(row.get("expires_at"))
        if expires_at is None or now > expires_at:
            raise AppAPIError(
                status_code=400,
                code="otp_expired",
                message="That reset code has expired. Please request a new one.",
            )

        attempts = int(row.get("attempts") or 0)
        if attempts >= OTP_MAX_ATTEMPTS:
            raise AppAPIError(
                status_code=429,
                code="otp_max_attempts",
                message="Too many incorrect code attempts. Please request a new reset code.",
            )

        if not constant_time_compare(hash_sha256_hex(clean_code), row["code_hash"]):
            new_attempts = attempts + 1
            await db.execute(
                "UPDATE otp_verifications SET attempts = ? WHERE id = ?",
                new_attempts,
                row["id"],
            )
            remaining = max(0, OTP_MAX_ATTEMPTS - new_attempts)
            if remaining == 0:
                raise AppAPIError(
                    status_code=429,
                    code="otp_max_attempts",
                    message="Too many incorrect code attempts. Please request a new reset code.",
                )
            raise AppAPIError(
                status_code=400,
                code="invalid_otp",
                message=f"Incorrect verification code. {remaining} attempt(s) remaining.",
            )

        user = await AuthService.get_user_by_email(db, normalized_email)
        if not user or not user.is_active:
            raise AppAPIError(
                status_code=400,
                code="invalid_or_expired_otp",
                message="That code is invalid or has expired.",
            )

        await db.execute(
            "UPDATE otp_verifications SET used_at = ? WHERE id = ? AND used_at IS NULL",
            now,
            row["id"],
        )
        return create_reset_token(
            email=normalized_email,
            otp_id=row["id"],
            session_version=user.session_version,
            expires_minutes=10,
        )

    @staticmethod
    async def reset_password(
        db: PostgresDatabase,
        reset_token: str,
        new_password: str,
        email_cfg: EmailRuntimeConfig,
        ip_address: Optional[str] = None,
    ) -> Tuple[str, SimpleNamespace]:
        pwd_err = validate_password_strength(new_password)
        if pwd_err:
            raise AppAPIError(status_code=400, code="weak_password", message=pwd_err)

        payload = decode_reset_token(reset_token)
        if not payload:
            raise AppAPIError(
                status_code=400,
                code="invalid_reset_token",
                message="Your password reset session expired. Please verify a new code.",
            )

        email = str(payload["sub"]).strip().lower()
        otp_id = str(payload["otp_id"])
        otp_row = await db.fetch_one(
            """
            SELECT id, payload_json, used_at FROM otp_verifications
            WHERE id = ? AND email = ? AND purpose = 'reset'
            LIMIT 1
            """,
            otp_id,
            email,
        )
        if not otp_row or not otp_row.get("used_at") or otp_row.get("payload_json") == "consumed":
            raise AppAPIError(
                status_code=400,
                code="reset_token_already_used",
                message="This reset link has already been used. Please request a new code.",
            )

        user = await AuthService.get_user_by_email(db, email)
        if not user or not user.is_active:
            raise AppAPIError(
                status_code=400,
                code="account_unavailable",
                message="Unable to update password for this account.",
            )

        if int(payload.get("sv") or 0) != int(user.session_version):
            raise AppAPIError(
                status_code=400,
                code="reset_token_superseded",
                message="Your password was already updated. Please sign in or request a new code.",
            )

        tries_ok, tries_retry = await check_rate_limit(db, f"reset_pwd_tries:{otp_id}", 5, 10 * 60)
        if not tries_ok:
            await db.execute(
                "UPDATE otp_verifications SET payload_json = 'consumed' WHERE id = ? AND payload_json IS NULL",
                otp_id,
            )
            raise AppAPIError(
                status_code=429,
                code="rate_limit_exceeded",
                message="Too many password reset attempts. Please request a new reset code.",
                retry_after=tries_retry,
            )

        if user.hashed_password and await verify_password(new_password, user.hashed_password):
            raise AppAPIError(
                status_code=400,
                code="password_reuse",
                message="New password must be different from your current password.",
            )

        hashed_pwd = await hash_password(new_password)
        now_dt = utcnow()
        await db.batch(
            [
                (
                    "UPDATE otp_verifications SET payload_json = 'consumed' WHERE id = ? AND payload_json IS NULL",
                    (otp_id,),
                ),
                (
                    """
                    UPDATE users
                    SET hashed_password = ?,
                        session_version = COALESCE(session_version, 1) + 1,
                        last_login = ?,
                        updated_at = ?
                    WHERE id = ?
                    """,
                    (hashed_pwd, now_dt, now_dt, str(user.id)),
                ),
            ]
        )

        updated_user = await AuthService.get_user_by_id(db, user.id)
        final_user = updated_user or user
        access_token = create_access_token(
            subject=str(final_user.id),
            session_version=final_user.session_version,
        )

        alert_sub, alert_html, alert_txt = build_password_changed_email(
            email_cfg, final_user.full_name, now_dt.isoformat(), ip_address=ip_address
        )
        schedule_background_email(
            send_critical_email(email_cfg, final_user.email, alert_sub, alert_html, alert_txt)
        )
        return access_token, final_user

    @staticmethod
    async def upsert_google_user(
        db: PostgresDatabase,
        google_sub: str,
        email: str,
        full_name: Optional[str],
        avatar_url: Optional[str],
        email_cfg: EmailRuntimeConfig,
        ip_address: Optional[str] = None,
    ) -> Tuple[str, SimpleNamespace]:
        normalized_email = email.strip().lower()
        clean_sub = google_sub.strip()
        clean_name = full_name.strip() if full_name and full_name.strip() else None
        clean_avatar = avatar_url.strip() if avatar_url and avatar_url.strip() else None
        now_dt = utcnow()
        now_iso = now_dt.isoformat()

        user = await AuthService.get_user_by_google_sub(db, clean_sub)
        if not user:
            user = await AuthService.get_user_by_email(db, normalized_email)

        if user:
            if not user.is_active:
                raise AppAPIError(
                    status_code=403,
                    code="account_deactivated",
                    message="Your account is deactivated. Please contact support.",
                )
            await db.execute(
                """
                UPDATE users
                SET google_sub = COALESCE(google_sub, ?),
                    full_name = COALESCE(full_name, ?),
                    avatar_url = COALESCE(avatar_url, ?),
                    email_verified = TRUE,
                    last_login = ?,
                    updated_at = ?
                WHERE id = ?
                """,
                clean_sub,
                clean_name,
                clean_avatar,
                now_dt,
                now_dt,
                str(user.id),
            )
            updated = await AuthService.get_user_by_id(db, user.id)
            final_user = updated or user
            sa_sub, sa_html, sa_txt = build_signin_alert_email(
                email_cfg,
                final_user.full_name,
                signin_method="Google Sign-In",
                ip_address=ip_address,
                signed_in_at_iso=now_iso,
            )
            schedule_background_email(
                send_critical_email(email_cfg, final_user.email, sa_sub, sa_html, sa_txt)
            )
            token = create_access_token(
                subject=str(final_user.id),
                session_version=final_user.session_version,
            )
            return token, final_user

        user_id = str(uuid.uuid4())
        await db.execute(
            """
            INSERT INTO users (
                id, email, hashed_password, full_name, google_sub, avatar_url,
                auth_provider, email_verified, session_version, is_active, is_admin,
                last_login, created_at, updated_at
            ) VALUES (?, ?, NULL, ?, ?, ?, 'google', TRUE, 1, TRUE, FALSE, ?, ?, ?)
            """,
            user_id,
            normalized_email,
            clean_name,
            clean_sub,
            clean_avatar,
            now_dt,
            now_dt,
            now_dt,
        )
        created = await AuthService.get_user_by_id(db, user_id)
        if not created:
            raise AppAPIError(
                status_code=500,
                code="google_account_creation_failed",
                message="Unable to finish Google Sign-In right now. Please try again.",
            )

        w_sub, w_html, w_txt = build_welcome_email(email_cfg, created.full_name, provider="google")
        schedule_background_email(
            send_critical_email(email_cfg, created.email, w_sub, w_html, w_txt)
        )
        sa_sub, sa_html, sa_txt = build_signin_alert_email(
            email_cfg,
            created.full_name,
            signin_method="Google Sign-In",
            ip_address=ip_address,
            signed_in_at_iso=now_iso,
        )
        schedule_background_email(
            send_critical_email(email_cfg, created.email, sa_sub, sa_html, sa_txt)
        )
        token = create_access_token(
            subject=str(created.id),
            session_version=created.session_version,
        )
        return token, created

    @staticmethod
    async def create_google_exchange_code(
        db: PostgresDatabase,
        user_id: str,
        session_version: int,
    ) -> str:
        """Create a single-use 60-second opaque code for cross-origin Google OAuth handoff."""
        raw_code = secrets.token_urlsafe(32)
        code_hash = hash_sha256_hex(raw_code)
        now = utcnow()
        expires_at = now + timedelta(seconds=60)
        payload_json = json.dumps(
            {"user_id": str(user_id), "session_version": int(session_version)}
        )
        await db.execute(
            """
            INSERT INTO otp_verifications (
                id, email, purpose, code_hash, payload_json, attempts,
                resend_count, last_sent_at, expires_at, used_at, created_at
            ) VALUES (?, ?, 'oauth_exchange', ?, ?, 0, 0, ?, ?, NULL, ?)
            """,
            str(uuid.uuid4()),
            str(user_id),
            code_hash,
            payload_json,
            now,
            expires_at,
            now,
        )
        return raw_code

    @staticmethod
    async def exchange_google_code(
        db: PostgresDatabase,
        request: Request,
        oauth_code: str,
    ) -> Tuple[str, SimpleNamespace]:
        """Atomically consume a single-use Google OAuth exchange code and issue session JWT."""
        client_ip = get_client_ip(request)
        ip_ok, ip_retry = await check_rate_limit(
            db, f"oauth_exchange_ip:{client_ip}", 30, OTP_WINDOW_SECONDS
        )
        if not ip_ok:
            raise AppAPIError(
                status_code=429,
                code="rate_limit_exceeded",
                message="Too many sign-in attempts from your network. Please try again later.",
                retry_after=ip_retry,
            )

        clean_code = (oauth_code or "").strip()
        if not clean_code:
            raise AppAPIError(
                status_code=400,
                code="invalid_oauth_code",
                message="Google sign-in code is missing. Please sign in again.",
            )

        now = utcnow()
        row = await db.fetch_one(
            """
            UPDATE otp_verifications
            SET used_at = ?
            WHERE code_hash = ? AND purpose = 'oauth_exchange' AND used_at IS NULL
            RETURNING *
            """,
            now,
            hash_sha256_hex(clean_code),
        )
        if not row:
            raise AppAPIError(
                status_code=400,
                code="invalid_oauth_code",
                message="Your Google sign-in session expired or was already used. Please try again.",
            )

        expires_at = parse_dt(row.get("expires_at"))
        if expires_at is None or now > expires_at:
            raise AppAPIError(
                status_code=400,
                code="expired_oauth_code",
                message="Your Google sign-in session expired. Please try again.",
            )

        payload = parse_json(row.get("payload_json"), {}) or {}
        user_id = payload.get("user_id")
        if not user_id:
            raise AppAPIError(
                status_code=400,
                code="invalid_oauth_code",
                message="Google sign-in could not be completed. Please try again.",
            )

        user = await AuthService.get_user_by_id(db, user_id)
        if not user or not user.is_active:
            raise AppAPIError(
                status_code=403,
                code="account_unavailable",
                message="Your account is unavailable or deactivated.",
            )

        token = create_access_token(
            subject=str(user.id),
            session_version=user.session_version,
        )
        return token, user

    @staticmethod
    async def update_user_avatar(
        db: PostgresDatabase,
        user_id: Union[str, uuid.UUID],
        avatar_url: Optional[str],
    ) -> Optional[SimpleNamespace]:
        now_dt = utcnow()
        await db.execute(
            "UPDATE users SET avatar_url = ?, updated_at = ? WHERE id = ?",
            avatar_url,
            now_dt,
            str(user_id),
        )
        return await AuthService.get_user_by_id(db, user_id)

    @staticmethod
    async def update_user_profile(
        db: PostgresDatabase,
        user_id: Union[str, uuid.UUID],
        full_name: str,
    ) -> Optional[SimpleNamespace]:
        clean_name = " ".join((full_name or "").strip().split())
        if not clean_name or len(clean_name) > 80:
            raise AppAPIError(
                status_code=400,
                code="invalid_full_name",
                message="Display name must be between 1 and 80 characters.",
            )
        now_dt = utcnow()
        await db.execute(
            "UPDATE users SET full_name = ?, updated_at = ? WHERE id = ?",
            clean_name,
            now_dt,
            str(user_id),
        )
        return await AuthService.get_user_by_id(db, user_id)


auth_service = AuthService()
