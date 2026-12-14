"""Transactional email delivery via Resend with theme-matched FormFlow templates."""
import html
import json
import logging
from dataclasses import dataclass
from typing import Any, Coroutine, Optional, Tuple
from urllib import error as urllib_error
from urllib import request as urllib_request

from app.core.config import settings
from app.core.errors import AppAPIError

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class EmailRuntimeConfig:
    api_key: str
    from_email: str
    api_url: str
    app_name: str
    app_base_url: str
    support_email: str
    owner_details: str

    @classmethod
    def from_settings(cls) -> "EmailRuntimeConfig":
        return cls(
            api_key=settings.RESEND_API_KEY,
            from_email=settings.RESEND_FROM_EMAIL,
            api_url=settings.RESEND_API_URL,
            app_name=settings.APP_DISPLAY_NAME,
            app_base_url=settings.APP_BASE_URL,
            support_email=settings.SUPPORT_EMAIL,
            owner_details=settings.OWNER_DETAILS,
        )


def _render_email_shell(
    cfg: EmailRuntimeConfig,
    title: str,
    badge: str,
    greeting: str,
    intro_html: str,
    highlight_html: str,
    outro_html: str,
) -> str:
    app_name = html.escape(cfg.app_name, quote=True)
    app_url = html.escape(cfg.app_base_url, quote=True)
    support_email = html.escape(cfg.support_email, quote=True)
    owner_details = html.escape(cfg.owner_details, quote=True)
    safe_title = html.escape(title, quote=True)
    safe_badge = html.escape(badge, quote=True)
    safe_greeting = html.escape(greeting, quote=True)

    return f"""<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="UTF-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1.0" />
  <title>{safe_title}</title>
</head>
<body style="margin:0;padding:0;background-color:#0B0E14;font-family:-apple-system,BlinkMacSystemFont,'Segoe UI',Roboto,Helvetica,Arial,sans-serif;color:#F8FAFC;">
  <table role="presentation" width="100%" cellspacing="0" cellpadding="0" style="background-color:#0B0E14;padding:32px 16px;">
    <tr>
      <td align="center">
        <table role="presentation" width="100%" cellspacing="0" cellpadding="0" style="max-width:560px;background-color:#131824;border:1px solid #262E42;border-radius:14px;overflow:hidden;">
          <tr>
            <td style="padding:22px 28px;background:linear-gradient(135deg,#131824 0%,#192033 100%);border-bottom:1px solid #262E42;">
              <table role="presentation" width="100%" cellspacing="0" cellpadding="0">
                <tr>
                  <td style="font-size:18px;font-weight:700;letter-spacing:-0.02em;color:#F8FAFC;">
                    <span style="display:inline-block;width:10px;height:10px;border-radius:3px;background-color:#6366F1;margin-right:8px;vertical-align:middle;"></span>{app_name}
                  </td>
                  <td align="right">
                    <span style="display:inline-block;padding:4px 10px;border-radius:999px;background-color:rgba(99,102,241,0.16);border:1px solid rgba(99,102,241,0.35);color:#A5B4FC;font-size:11px;font-weight:600;letter-spacing:0.04em;text-transform:uppercase;">{safe_badge}</span>
                  </td>
                </tr>
              </table>
            </td>
          </tr>
          <tr>
            <td style="padding:28px;">
              <h1 style="margin:0 0 12px 0;font-size:20px;line-height:1.35;font-weight:700;color:#F8FAFC;">{safe_title}</h1>
              <p style="margin:0 0 14px 0;font-size:14px;line-height:1.6;color:#CBD5E1;">{safe_greeting}</p>
              <div style="font-size:14px;line-height:1.65;color:#CBD5E1;margin-bottom:20px;">{intro_html}</div>
              {highlight_html}
              <div style="font-size:13px;line-height:1.6;color:#94A3B8;margin-top:20px;">{outro_html}</div>
            </td>
          </tr>
          <tr>
            <td style="padding:18px 28px;background-color:#0F1420;border-top:1px solid #262E42;font-size:12px;line-height:1.6;color:#94A3B8;">
              <div style="color:#CBD5E1;font-weight:600;margin-bottom:4px;">{owner_details}</div>
              <div>App: <a href="{app_url}" style="color:#818CF8;text-decoration:none;">{app_url}</a></div>
              <div>Support: <a href="mailto:{support_email}" style="color:#818CF8;text-decoration:none;">{support_email}</a></div>
            </td>
          </tr>
        </table>
      </td>
    </tr>
  </table>
</body>
</html>"""


async def send_resend_email(
    cfg: EmailRuntimeConfig,
    to_email: str,
    subject: str,
    html_body: str,
    text_body: str,
) -> Tuple[int, str]:
    """Send email via Resend REST API using Workers fetch (with CPython fallback)."""
    if not cfg.api_key:
        raise AppAPIError(
            status_code=503,
            code="email_service_not_configured",
            message="Email delivery is not configured yet. Please contact support.",
        )

    payload_str = json.dumps(
        {
            "from": cfg.from_email,
            "to": [to_email],
            "subject": subject,
            "html": html_body,
            "text": text_body,
        }
    )
    headers = {
        "Authorization": f"Bearer {cfg.api_key}",
        "Content-Type": "application/json",
    }

    try:
        from workers import fetch as worker_fetch

        resp = await worker_fetch(
            cfg.api_url,
            method="POST",
            headers=headers,
            body=payload_str,
        )
        status_code = int(resp.status)
        body_text = await resp.text()
        return status_code, body_text
    except ImportError:
        req = urllib_request.Request(
            cfg.api_url,
            data=payload_str.encode("utf-8"),
            headers=headers,
            method="POST",
        )
        try:
            with urllib_request.urlopen(req, timeout=15) as r:
                return int(r.status), r.read().decode("utf-8", errors="replace")
        except urllib_error.HTTPError as e:
            return int(e.code), e.read().decode("utf-8", errors="replace")


async def send_critical_email(
    cfg: EmailRuntimeConfig,
    to_email: str,
    subject: str,
    html_body: str,
    text_body: str,
) -> None:
    """Send an awaited email (such as OTP) and map transient provider failures cleanly."""
    try:
        status_code, _ = await send_resend_email(cfg, to_email, subject, html_body, text_body)
    except AppAPIError:
        raise
    except Exception:
        raise AppAPIError(
            status_code=503,
            code="email_service_unavailable",
            message="Our email service is temporarily unreachable. Please try again shortly.",
        )

    if status_code == 429:
        raise AppAPIError(
            status_code=429,
            code="email_rate_limited",
            message="Email sending is temporarily rate limited. Please wait a minute and try again.",
            retry_after=60,
        )
    if status_code >= 500 or status_code == 503:
        raise AppAPIError(
            status_code=503,
            code="email_service_unavailable",
            message="Our email service is temporarily unavailable. Please try again shortly.",
        )
    if status_code >= 400:
        raise AppAPIError(
            status_code=502,
            code="email_delivery_failed",
            message="We could not deliver the verification email. Please verify your email address and try again.",
        )


def schedule_background_email(coro: Coroutine[Any, Any, None]) -> None:
    """Schedule non-blocking email delivery using Cloudflare wait_until or asyncio task."""
    async def _safe_runner() -> None:
        try:
            await coro
        except Exception as exc:
            logger.warning("Background email task failed: %s", exc)

    try:
        from workers import wait_until
        from workers.asgi import run_in_background

        wait_until(run_in_background(_safe_runner()))
        return
    except Exception:
        pass

    import asyncio

    try:
        asyncio.create_task(_safe_runner())
    except Exception:
        pass


def build_signup_otp_email(cfg: EmailRuntimeConfig, recipient_name: Optional[str], otp_code: str) -> Tuple[str, str, str]:
    name = recipient_name.strip() if recipient_name and recipient_name.strip() else "there"
    safe_code = html.escape(otp_code, quote=True)
    subject = f"{cfg.app_name}: Verify your email ({otp_code})"
    html_body = _render_email_shell(
        cfg=cfg,
        title="Verify your email address",
        badge="Verification Code",
        greeting=f"Hi {name},",
        intro_html=f"Enter the 6-digit verification code below to finish creating your {html.escape(cfg.app_name)} account:",
        highlight_html=(
            f'<div style="background-color:#0B0E14;border:1px solid #312E81;border-radius:10px;padding:18px;text-align:center;">'
            f'<div style="font-family:ui-monospace,SFMono-Regular,Menlo,Consolas,monospace;font-size:30px;font-weight:700;letter-spacing:8px;color:#A5B4FC;">{safe_code}</div>'
            f'<div style="margin-top:8px;font-size:12px;color:#94A3B8;">Expires in 10 minutes</div>'
            f"</div>"
        ),
        outro_html="If you did not request this account, you can safely ignore this message.",
    )
    text_body = (
        f"{cfg.app_name} - Verify your email address\n\n"
        f"Hi {name},\n\n"
        f"Your 6-digit verification code is: {otp_code}\n"
        f"This code expires in 10 minutes.\n\n"
        f"If you did not request this account, you can safely ignore this message.\n\n"
        f"--\n{cfg.owner_details}\n{cfg.app_base_url}\nSupport: {cfg.support_email}\n"
    )
    return subject, html_body, text_body


def build_welcome_email(cfg: EmailRuntimeConfig, recipient_name: Optional[str], provider: str = "email") -> Tuple[str, str, str]:
    name = recipient_name.strip() if recipient_name and recipient_name.strip() else "there"
    subject = f"Welcome to {cfg.app_name}"
    via_text = "via Google Sign-In" if provider == "google" else "with a verified email address"
    html_body = _render_email_shell(
        cfg=cfg,
        title=f"Welcome to {cfg.app_name}",
        badge="Account Ready",
        greeting=f"Hi {name},",
        intro_html=(
            f"Your {html.escape(cfg.app_name)} workspace account has been created {html.escape(via_text)}. "
            "You can now build dynamic forms, configure conditional rules, publish shareable links, and review analytics."
        ),
        highlight_html=(
            f'<div style="text-align:left;padding:6px 0;">'
            f'<a href="{html.escape(cfg.app_base_url + "/app", quote=True)}" style="display:inline-block;padding:11px 20px;background-color:#6366F1;color:#FFFFFF;font-size:13px;font-weight:600;border-radius:8px;text-decoration:none;">Open Workspace</a>'
            f"</div>"
        ),
        outro_html=f"Need help getting started? Reach out to {html.escape(cfg.support_email)}.",
    )
    text_body = (
        f"Welcome to {cfg.app_name}\n\n"
        f"Hi {name},\n\n"
        f"Your {cfg.app_name} account is ready ({via_text}).\n"
        f"Open your workspace: {cfg.app_base_url}/app\n\n"
        f"--\n{cfg.owner_details}\n{cfg.app_base_url}\nSupport: {cfg.support_email}\n"
    )
    return subject, html_body, text_body


def build_reset_otp_email(cfg: EmailRuntimeConfig, recipient_name: Optional[str], otp_code: str) -> Tuple[str, str, str]:
    name = recipient_name.strip() if recipient_name and recipient_name.strip() else "there"
    safe_code = html.escape(otp_code, quote=True)
    subject = f"{cfg.app_name}: Password reset code ({otp_code})"
    html_body = _render_email_shell(
        cfg=cfg,
        title="Reset your password",
        badge="Security Code",
        greeting=f"Hi {name},",
        intro_html=(
            f"We received a request to reset the password for your {html.escape(cfg.app_name)} account. "
            "Enter this 6-digit code to continue:"
        ),
        highlight_html=(
            f'<div style="background-color:#0B0E14;border:1px solid #312E81;border-radius:10px;padding:18px;text-align:center;">'
            f'<div style="font-family:ui-monospace,SFMono-Regular,Menlo,Consolas,monospace;font-size:30px;font-weight:700;letter-spacing:8px;color:#A5B4FC;">{safe_code}</div>'
            f'<div style="margin-top:8px;font-size:12px;color:#94A3B8;">Expires in 10 minutes &middot; Single use</div>'
            f"</div>"
        ),
        outro_html=(
            "If you did not request a password reset, you can safely ignore this email — your password has not changed."
        ),
    )
    text_body = (
        f"{cfg.app_name} - Reset your password\n\n"
        f"Hi {name},\n\n"
        f"Your 6-digit password reset code is: {otp_code}\n"
        f"This code expires in 10 minutes and can only be used once.\n\n"
        f"If you did not request a password reset, ignore this email.\n\n"
        f"--\n{cfg.owner_details}\n{cfg.app_base_url}\nSupport: {cfg.support_email}\n"
    )
    return subject, html_body, text_body


def build_password_changed_email(
    cfg: EmailRuntimeConfig,
    recipient_name: Optional[str],
    changed_at_iso: str,
) -> Tuple[str, str, str]:
    name = recipient_name.strip() if recipient_name and recipient_name.strip() else "there"
    subject = f"{cfg.app_name}: Your password was changed"
    safe_time = html.escape(changed_at_iso, quote=True)
    html_body = _render_email_shell(
        cfg=cfg,
        title="Password changed",
        badge="Security Alert",
        greeting=f"Hi {name},",
        intro_html=(
            f"The password for your {html.escape(cfg.app_name)} account was updated and all prior sessions were signed out."
        ),
        highlight_html=(
            f'<div style="background-color:#0B0E14;border:1px solid rgba(16,185,129,0.35);border-radius:10px;padding:14px 16px;font-size:13px;color:#A7F3D0;">'
            f"Changed at (UTC): <strong style=\"color:#ECFDF5;\">{safe_time}</strong>"
            f"</div>"
        ),
        outro_html=(
            f"If you did not make this change, contact us immediately at "
            f'<a href="mailto:{html.escape(cfg.support_email, quote=True)}" style="color:#818CF8;text-decoration:none;">{html.escape(cfg.support_email)}</a>.'
        ),
    )
    text_body = (
        f"{cfg.app_name} - Security Alert: Password Changed\n\n"
        f"Hi {name},\n\n"
        f"Your account password was changed at {changed_at_iso} (UTC), and all previous sessions were signed out.\n\n"
        f"If this was not you, contact {cfg.support_email} immediately.\n\n"
        f"--\n{cfg.owner_details}\n{cfg.app_base_url}\nSupport: {cfg.support_email}\n"
    )
    return subject, html_body, text_body
