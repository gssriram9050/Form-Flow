"""Transactional email delivery via Resend with neon-themed FormFlow templates."""
import html
import json
import logging
from dataclasses import dataclass
from datetime import datetime, timezone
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
    app_frontend_url: str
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
            app_frontend_url=settings.APP_FRONTEND_URL,
            support_email=settings.SUPPORT_EMAIL,
            owner_details=settings.OWNER_DETAILS,
        )


def _format_utc_timestamp(raw_iso: Optional[str] = None) -> str:
    """Format an ISO timestamp (or current UTC time) as '14 Dec 2026, 12:52 UTC'."""
    dt: Optional[datetime] = None
    if raw_iso:
        try:
            dt = datetime.fromisoformat(str(raw_iso).replace("Z", "+00:00"))
        except Exception:
            dt = None
    if dt is None:
        dt = datetime.now(timezone.utc)
    elif dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    else:
        dt = dt.astimezone(timezone.utc)
    return dt.strftime("%d %b %Y, %H:%M UTC")


def _render_email_shell(
    cfg: EmailRuntimeConfig,
    title: str,
    badge: str,
    greeting: str,
    intro_html: str,
    highlight_html: str,
    outro_html: str,
    accent_hex: str,
    pill_bg: str,
    pill_border: str,
    pill_text: str,
) -> str:
    app_name = html.escape(cfg.app_name, quote=True)
    frontend_url = html.escape(cfg.app_frontend_url, quote=True)
    support_email = html.escape(cfg.support_email, quote=True)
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
<body style="margin:0;padding:0;background-color:#0B1120;font-family:-apple-system,BlinkMacSystemFont,'Segoe UI',Roboto,Helvetica,Arial,sans-serif;color:#F8FAFC;">
  <table role="presentation" width="100%" cellspacing="0" cellpadding="0" style="background-color:#0B1120;padding:32px 16px;">
    <tr>
      <td align="center">
        <table role="presentation" width="100%" cellspacing="0" cellpadding="0" style="max-width:560px;background-color:#0F172A;border:1px solid #1E293B;border-radius:14px;overflow:hidden;">
          <tr>
            <td style="height:4px;background-color:{accent_hex};font-size:0;line-height:0;">&nbsp;</td>
          </tr>
          <tr>
            <td style="padding:20px 28px;background-color:#0F172A;border-bottom:1px solid #1E293B;">
              <table role="presentation" width="100%" cellspacing="0" cellpadding="0">
                <tr>
                  <td style="font-size:17px;font-weight:700;letter-spacing:-0.02em;color:#F8FAFC;">
                    <span style="display:inline-block;width:10px;height:10px;border-radius:3px;background-color:{accent_hex};margin-right:9px;vertical-align:middle;"></span>{app_name}
                  </td>
                  <td align="right">
                    <span style="display:inline-block;padding:4px 10px;border-radius:999px;background-color:{pill_bg};border:1px solid {pill_border};color:{pill_text};font-size:11px;font-weight:700;letter-spacing:0.05em;text-transform:uppercase;">{safe_badge}</span>
                  </td>
                </tr>
              </table>
            </td>
          </tr>
          <tr>
            <td style="padding:28px;">
              <h1 style="margin:0 0 12px 0;font-size:21px;line-height:1.35;font-weight:700;color:#F8FAFC;letter-spacing:-0.015em;">{safe_title}</h1>
              <p style="margin:0 0 12px 0;font-size:14px;line-height:1.6;color:#CBD5E1;">{safe_greeting}</p>
              <div style="font-size:14px;line-height:1.65;color:#CBD5E1;margin-bottom:20px;">{intro_html}</div>
              {highlight_html}
              <div style="font-size:13px;line-height:1.6;color:#94A3B8;margin-top:20px;">{outro_html}</div>
            </td>
          </tr>
          <tr>
            <td style="padding:18px 28px;background-color:#0B1120;border-top:1px solid #1E293B;font-size:12px;line-height:1.7;color:#94A3B8;">
              <div style="color:#E2E8F0;font-weight:600;margin-bottom:2px;">FormFlow &mdash; Dynamic Workflow &amp; Form Automation</div>
              <div>Workspace: <a href="{frontend_url}" style="color:{accent_hex};text-decoration:none;">{frontend_url}</a></div>
              <div>Support: <a href="mailto:{support_email}" style="color:{accent_hex};text-decoration:none;">{support_email}</a></div>
            </td>
          </tr>
        </table>
      </td>
    </tr>
  </table>
</body>
</html>"""


def _sanitize_header_address(value: str, label: str) -> str:
    cleaned = (value or "").strip()
    if "\r" in cleaned or "\n" in cleaned:
        raise AppAPIError(
            status_code=400,
            code="invalid_email_header",
            message=f"Invalid {label} header value.",
        )
    return cleaned


def build_resend_payload(
    cfg: EmailRuntimeConfig,
    to_email: str,
    subject: str,
    html_body: str,
    text_body: str,
) -> dict:
    """Build the Resend REST API payload with reply_to set to the configured support email."""
    safe_from = _sanitize_header_address(cfg.from_email, "sender")
    safe_to = _sanitize_header_address(to_email, "recipient")
    safe_reply_to = _sanitize_header_address(
        cfg.support_email or settings.SUPPORT_EMAIL or "gssriram@gssriram.live",
        "reply_to",
    )
    safe_subject = (subject or "").replace("\r", " ").replace("\n", " ").strip()
    return {
        "from": safe_from,
        "to": [safe_to],
        "reply_to": safe_reply_to,
        "subject": safe_subject,
        "html": html_body,
        "text": text_body,
    }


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

    payload_str = json.dumps(build_resend_payload(cfg, to_email, subject, html_body, text_body))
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


def _plain_text_footer(cfg: EmailRuntimeConfig) -> str:
    return (
        "FormFlow: Dynamic Workflow & Form Automation\n"
        f"Workspace: {cfg.app_frontend_url}\n"
        f"Support: {cfg.support_email}\n"
    )


def build_signup_otp_email(cfg: EmailRuntimeConfig, recipient_name: Optional[str], otp_code: str) -> Tuple[str, str, str]:
    name = recipient_name.strip() if recipient_name and recipient_name.strip() else "there"
    safe_code = html.escape(otp_code, quote=True)
    safe_app = html.escape(cfg.app_name, quote=True)
    subject = f"Verify your {cfg.app_name} email ({otp_code})"
    html_body = _render_email_shell(
        cfg=cfg,
        title=f"Verify your {cfg.app_name} email",
        badge="EMAIL VERIFICATION",
        greeting=f"Hi {name},",
        intro_html=f"Enter this 6-digit verification code in {safe_app} to confirm your email address and activate your workspace.",
        highlight_html=(
            f'<div style="background-color:#0B1120;border:1px solid rgba(56,189,248,0.38);border-radius:10px;padding:20px;text-align:center;">'
            f'<div style="font-family:ui-monospace,SFMono-Regular,Menlo,Consolas,monospace;font-size:32px;font-weight:700;letter-spacing:8px;color:#38BDF8;">{safe_code}</div>'
            f'<div style="margin-top:8px;font-size:12px;color:#94A3B8;">Expires in 10 minutes</div>'
            f"</div>"
        ),
        outro_html="Didn't request this signup? You can safely ignore this email and no account will be created.",
        accent_hex="#38BDF8",
        pill_bg="rgba(56,189,248,0.14)",
        pill_border="rgba(56,189,248,0.38)",
        pill_text="#7DD3FC",
    )
    text_body = (
        f"Hi {name},\n\n"
        f"Your {cfg.app_name} verification code is {otp_code}.\n"
        f"This code expires in 10 minutes.\n\n"
        f"Didn't request this signup? You can ignore this email and no account will be created.\n\n"
        + _plain_text_footer(cfg)
    )
    return subject, html_body, text_body


def build_welcome_email(cfg: EmailRuntimeConfig, recipient_name: Optional[str], provider: str = "email") -> Tuple[str, str, str]:
    name = recipient_name.strip() if recipient_name and recipient_name.strip() else "there"
    safe_app = html.escape(cfg.app_name, quote=True)
    safe_frontend = html.escape(cfg.app_frontend_url, quote=True)
    safe_support = html.escape(cfg.support_email, quote=True)
    subject = f"Welcome to {cfg.app_name}"
    method_note = "Google Sign-In" if provider == "google" else "your verified email"
    html_body = _render_email_shell(
        cfg=cfg,
        title=f"Welcome to {cfg.app_name}",
        badge="ACCOUNT ACTIVE",
        greeting=f"Hi {name},",
        intro_html=(
            f"Your {safe_app} account is now active via {html.escape(method_note)}. "
            "Build dynamic forms, configure conditional logic rules, automate digital workflows, and inspect real-time analytics from one workspace."
        ),
        highlight_html=(
            f'<div style="background-color:#0B1120;border:1px solid rgba(16,185,129,0.34);border-radius:10px;padding:18px 20px;">'
            f'<a href="{safe_frontend}" style="display:inline-block;padding:11px 20px;background-color:#10B981;color:#052E16;font-size:13px;font-weight:700;border-radius:8px;text-decoration:none;">Open FormFlow Workspace</a>'
            f"</div>"
        ),
        outro_html=f'Need help getting started? Reach support anytime at <a href="mailto:{safe_support}" style="color:#10B981;text-decoration:none;">{safe_support}</a>.',
        accent_hex="#10B981",
        pill_bg="rgba(16,185,129,0.14)",
        pill_border="rgba(16,185,129,0.38)",
        pill_text="#6EE7B7",
    )
    text_body = (
        f"Hi {name},\n\n"
        f"Welcome to {cfg.app_name}. Your account is active via {method_note}.\n"
        f"Build dynamic forms, configure conditional logic, and automate data workflows:\n"
        f"Open FormFlow Workspace: {cfg.app_frontend_url}\n\n"
        f"Support: {cfg.support_email}\n\n"
        + _plain_text_footer(cfg)
    )
    return subject, html_body, text_body


def build_reset_otp_email(cfg: EmailRuntimeConfig, recipient_name: Optional[str], otp_code: str) -> Tuple[str, str, str]:
    name = recipient_name.strip() if recipient_name and recipient_name.strip() else "there"
    safe_code = html.escape(otp_code, quote=True)
    safe_app = html.escape(cfg.app_name, quote=True)
    subject = f"Reset your {cfg.app_name} password ({otp_code})"
    html_body = _render_email_shell(
        cfg=cfg,
        title=f"Reset your {cfg.app_name} password",
        badge="PASSWORD RESET",
        greeting=f"Hi {name},",
        intro_html=f"Enter this 6-digit verification code to choose a new {safe_app} password:",
        highlight_html=(
            f'<div style="background-color:#0B1120;border:1px solid rgba(245,158,11,0.42);border-radius:10px;padding:20px;text-align:center;">'
            f'<div style="font-family:ui-monospace,SFMono-Regular,Menlo,Consolas,monospace;font-size:32px;font-weight:700;letter-spacing:8px;color:#F59E0B;">{safe_code}</div>'
            f'<div style="margin-top:8px;font-size:12px;color:#FCD34D;">Expires in 10 minutes &middot; Single use</div>'
            f"</div>"
        ),
        outro_html="Never share this verification code with anyone. FormFlow support will never ask for it. If you did not request a reset, you can ignore this email.",
        accent_hex="#F59E0B",
        pill_bg="rgba(245,158,11,0.14)",
        pill_border="rgba(245,158,11,0.38)",
        pill_text="#FCD34D",
    )
    text_body = (
        f"Hi {name},\n\n"
        f"Your {cfg.app_name} password reset code is {otp_code}.\n"
        f"It expires in 10 minutes and can only be used once.\n\n"
        f"Never share this code with anyone. If you did not request a password reset, ignore this email.\n\n"
        + _plain_text_footer(cfg)
    )
    return subject, html_body, text_body


def build_password_changed_email(
    cfg: EmailRuntimeConfig,
    recipient_name: Optional[str],
    changed_at_iso: str,
) -> Tuple[str, str, str]:
    name = recipient_name.strip() if recipient_name and recipient_name.strip() else "there"
    formatted_time = _format_utc_timestamp(changed_at_iso)
    safe_time = html.escape(formatted_time, quote=True)
    safe_app = html.escape(cfg.app_name, quote=True)
    safe_support = html.escape(cfg.support_email, quote=True)
    subject = f"Your {cfg.app_name} password was changed"
    html_body = _render_email_shell(
        cfg=cfg,
        title=f"Your {cfg.app_name} password was changed",
        badge="SECURITY ALERT",
        greeting=f"Hi {name},",
        intro_html=(
            f"The password for your {safe_app} account was updated, and all previous sessions were signed out."
        ),
        highlight_html=(
            f'<div style="background-color:#0B1120;border:1px solid #1E293B;border-radius:10px;padding:14px 16px;margin-bottom:14px;">'
            f'<div style="font-size:12px;color:#94A3B8;margin-bottom:4px;">Event Time</div>'
            f'<div style="font-size:14px;font-weight:700;color:#F8FAFC;margin-bottom:8px;">{safe_time}</div>'
            f'<div style="font-size:12px;color:#FDA4AF;">All active sessions have been signed out.</div>'
            f"</div>"
            f'<div style="background-color:rgba(244,63,94,0.10);border:1px solid rgba(244,63,94,0.42);border-radius:10px;padding:14px 16px;font-size:13px;line-height:1.6;color:#FECDD3;">'
            f'Didn&rsquo;t make this change? Contact support immediately at <a href="mailto:{safe_support}" style="color:#FDA4AF;font-weight:700;text-decoration:underline;">{safe_support}</a>.'
            f"</div>"
        ),
        outro_html="If this was you, no further action is needed.",
        accent_hex="#F43F5E",
        pill_bg="rgba(244,63,94,0.14)",
        pill_border="rgba(244,63,94,0.40)",
        pill_text="#FDA4AF",
    )
    text_body = (
        f"Hi {name},\n\n"
        f"Your {cfg.app_name} password was changed on {formatted_time}, and all active sessions have been signed out.\n"
        f"Didn't make this change? Contact support immediately at {cfg.support_email}.\n\n"
        + _plain_text_footer(cfg)
    )
    return subject, html_body, text_body
