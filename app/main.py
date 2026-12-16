"""
Main Application Entry Point.

Initializes the FastAPI application, registers middleware (CORS), sets up lifecycle handlers,
mounts API routers, and defines the root welcoming endpoint.
"""
import logging
from contextlib import asynccontextmanager
from pathlib import Path
from typing import AsyncGenerator
from urllib.parse import urlsplit
from fastapi import FastAPI, Request, Response
from fastapi.openapi.docs import get_swagger_ui_html
from fastapi.responses import HTMLResponse, JSONResponse
from app.core.config import settings
from app.core.errors import AppAPIError, app_error_response
from app.core.runtime_env import reset_request_env, set_request_env
from app.api.v1.api import api_router
from app.api.v1.endpoints import auth as auth_endpoints

logger = logging.getLogger("formflow")


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncGenerator[None, None]:
    """Application lifespan manager for startup and shutdown logging."""
    logger.info("Starting %s (v%s) in %s mode", settings.APP_NAME, settings.APP_VERSION, settings.APP_ENV)
    logger.info("Database target: Cloudflare D1 (%s)", settings.DATABASE_NAME)
    yield
    logger.info("Shutting down %s cleanly", settings.APP_NAME)


# Create FastAPI application instance
app = FastAPI(
    title="FormFlow",
    version=settings.APP_VERSION,
    description="Dynamic Workflow Automation & Digital Data Collection System",
    openapi_url=f"{settings.API_V1_STR}/openapi.json",
    docs_url=None,
    redoc_url="/redoc",
    lifespan=lifespan
)


SWAGGER_FAVICON_DATA_URI = (
    "data:image/svg+xml,%3Csvg%20xmlns%3D'http%3A%2F%2Fwww.w3.org%2F2000%2Fsvg'%20viewBox%3D'0%200%2032%2032'%3E"
    "%3Crect%20width%3D'32'%20height%3D'32'%20rx%3D'8'%20fill%3D'%230F131C'%2F%3E"
    "%3Crect%20x%3D'1'%20y%3D'1'%20width%3D'30'%20height%3D'30'%20rx%3D'7'%20fill%3D'none'%20stroke%3D'%236366F1'%20stroke-opacity%3D'0.45'%20stroke-width%3D'1.5'%2F%3E"
    "%3Cg%20fill%3D'none'%20stroke%3D'%23818CF8'%20stroke-width%3D'2.1'%20stroke-linecap%3D'round'%20stroke-linejoin%3D'round'%20transform%3D'translate(4%2C4)'%3E"
    "%3Crect%20x%3D'3'%20y%3D'3'%20width%3D'6'%20height%3D'6'%20rx%3D'1.5'%2F%3E"
    "%3Crect%20x%3D'15'%20y%3D'4'%20width%3D'6'%20height%3D'5'%20rx%3D'1.5'%20stroke%3D'%2338BDF8'%2F%3E"
    "%3Crect%20x%3D'15'%20y%3D'15'%20width%3D'6'%20height%3D'6'%20rx%3D'1.5'%20stroke%3D'%2338BDF8'%2F%3E"
    "%3Cpath%20d%3D'M9%206h6'%2F%3E%3Cpath%20d%3D'M6%209v6a3%203%200%200%200%203%203h6'%2F%3E%3C%2Fg%3E%3C%2Fsvg%3E"
)

SWAGGER_OBSIDIAN_THEME = """
<link rel="preconnect" href="https://fonts.googleapis.com">
<link rel="preconnect" href="https://fonts.gstatic.com" crossorigin>
<link href="https://fonts.googleapis.com/css2?family=JetBrains+Mono:wght@400;500;600&family=Plus+Jakarta+Sans:wght@400;500;600;700&display=swap" rel="stylesheet">
<style>
  html, body {
    background-color: #080A0F !important;
    background-image:
      radial-gradient(ellipse 75% 40% at 50% -10%, rgba(99, 102, 241, 0.08), transparent 70%),
      radial-gradient(rgba(255, 255, 255, 0.035) 1px, transparent 1px) !important;
    background-size: 100% 100%, 24px 24px !important;
    color: #F8FAFC !important;
    font-family: 'Plus Jakarta Sans', -apple-system, BlinkMacSystemFont, sans-serif !important;
    -webkit-font-smoothing: antialiased;
    margin: 0 !important;
    padding: 0 !important;
    overflow-x: hidden;
  }
  .swagger-ui, .swagger-ui * {
    font-family: 'Plus Jakarta Sans', -apple-system, BlinkMacSystemFont, sans-serif;
  }
  .swagger-ui code, .swagger-ui pre, .swagger-ui .opblock-summary-path,
  .swagger-ui .opblock-summary-method, .swagger-ui .parameter__name,
  .swagger-ui .parameter__type, .swagger-ui .response-col_status,
  .swagger-ui textarea, .swagger-ui input, .swagger-ui .prop-format {
    font-family: 'JetBrains Mono', ui-monospace, SFMono-Regular, monospace !important;
  }
  .swagger-ui .topbar {
    background-color: #0F131C !important;
    border-bottom: 1px solid rgba(255, 255, 255, 0.08) !important;
    padding: 14px 24px !important;
    position: relative !important;
  }
  .swagger-ui .topbar a { color: #F8FAFC !important; }
  .swagger-ui .wrapper {
    max-width: 1240px !important;
    padding: 0 24px !important;
  }
  .swagger-ui .information-container {
    padding: 28px 0 12px !important;
    margin-top: 0 !important;
    overflow: visible !important;
  }
  .swagger-ui .info {
    margin: 12px 0 24px !important;
    overflow: visible !important;
  }
  .swagger-ui .info .title {
    color: #F8FAFC !important;
    font-weight: 700 !important;
    line-height: 1.3 !important;
    padding-top: 4px !important;
  }
  .swagger-ui .info h1, .swagger-ui .info h2,
  .swagger-ui .info h3, .swagger-ui .info p, .swagger-ui .info li,
  .swagger-ui .opblock-tag, .swagger-ui .opblock-tag small,
  .swagger-ui .opblock-description-wrapper p, .swagger-ui .opblock-summary-description,
  .swagger-ui .opblock-summary-path, .swagger-ui .parameter__name,
  .swagger-ui .response-col_status, .swagger-ui .response-col_description,
  .swagger-ui .tab li, .swagger-ui label, .swagger-ui .model-title,
  .swagger-ui .model, .swagger-ui .prop-name, .swagger-ui table thead tr th,
  .swagger-ui table thead tr td, .swagger-ui table tbody tr td,
  .swagger-ui .renderedMarkdown p, .swagger-ui .parameters-col_description,
  .swagger-ui .parameter__default, .swagger-ui .prop {
    color: #E2E8F0 !important;
  }
  .swagger-ui .info .title small { background: #4F46E5 !important; border-radius: 999px !important; }
  .swagger-ui .info a { color: #818CF8 !important; }
  .swagger-ui .scheme-container {
    background: transparent !important;
    border: none !important;
    box-shadow: none !important;
    padding: 0 24px 16px !important;
    max-width: 1240px !important;
    margin: 0 auto !important;
    display: flex !important;
    justify-content: flex-end !important;
    align-items: center !important;
  }
  .swagger-ui .scheme-container .schemes.wrapper {
    width: auto !important;
    max-width: none !important;
    margin: 0 !important;
    padding: 0 !important;
    display: flex !important;
    justify-content: flex-end !important;
    align-items: center !important;
    gap: 12px !important;
  }
  .swagger-ui .scheme-container .auth-wrapper {
    padding: 0 !important;
    margin: 0 !important;
    justify-content: flex-end !important;
  }
  .swagger-ui .opblock-tag {
    border-bottom: 1px solid rgba(255, 255, 255, 0.08) !important;
  }
  .swagger-ui .opblock {
    background: #0F131C !important;
    border: 1px solid rgba(255, 255, 255, 0.08) !important;
    border-radius: 10px !important;
    box-shadow: inset 0 1px 0 rgba(255, 255, 255, 0.05) !important;
  }
  .swagger-ui .opblock .opblock-section-header {
    background: #151B28 !important;
    border-bottom: 1px solid rgba(255, 255, 255, 0.08) !important;
    box-shadow: none !important;
  }
  .swagger-ui .opblock .opblock-section-header h4 { color: #F8FAFC !important; }
  .swagger-ui .opblock.opblock-get { border-color: rgba(56, 189, 248, 0.35) !important; }
  .swagger-ui .opblock.opblock-get .opblock-summary-method { background: #0284C7 !important; }
  .swagger-ui .opblock.opblock-post { border-color: rgba(16, 185, 129, 0.35) !important; }
  .swagger-ui .opblock.opblock-post .opblock-summary-method { background: #059669 !important; }
  .swagger-ui .opblock.opblock-put, .swagger-ui .opblock.opblock-patch { border-color: rgba(245, 158, 11, 0.35) !important; }
  .swagger-ui .opblock.opblock-put .opblock-summary-method,
  .swagger-ui .opblock.opblock-patch .opblock-summary-method { background: #D97706 !important; }
  .swagger-ui .opblock.opblock-delete { border-color: rgba(239, 68, 68, 0.35) !important; }
  .swagger-ui .opblock.opblock-delete .opblock-summary-method { background: #DC2626 !important; }
  .swagger-ui input[type="text"], .swagger-ui input[type="password"],
  .swagger-ui input[type="email"], .swagger-ui input[type="search"],
  .swagger-ui textarea, .swagger-ui select {
    background: #0B0E16 !important;
    color: #F8FAFC !important;
    border: 1px solid rgba(255, 255, 255, 0.14) !important;
    border-radius: 7px !important;
  }
  .swagger-ui input:focus, .swagger-ui textarea:focus, .swagger-ui select:focus {
    border-color: #6366F1 !important;
    outline: none !important;
    box-shadow: 0 0 0 2px rgba(99, 102, 241, 0.25) !important;
  }
  .swagger-ui .btn {
    background: #151B28 !important;
    color: #F8FAFC !important;
    border: 1px solid rgba(255, 255, 255, 0.14) !important;
    border-radius: 7px !important;
    box-shadow: none !important;
  }
  .swagger-ui .btn:hover { border-color: #6366F1 !important; }
  .swagger-ui .btn.authorize {
    background: rgba(99, 102, 241, 0.14) !important;
    border: 1px solid rgba(99, 102, 241, 0.45) !important;
    color: #A5B4FC !important;
    border-radius: 8px !important;
    height: 36px !important;
    padding: 0 15px !important;
    margin: 0 !important;
    line-height: 1 !important;
    font-size: 13px !important;
    font-weight: 600 !important;
    display: inline-flex !important;
    align-items: center !important;
    justify-content: center !important;
    gap: 8px !important;
    transition: background 150ms ease, border-color 150ms ease, color 150ms ease !important;
  }
  .swagger-ui .btn.authorize:hover {
    background: rgba(99, 102, 241, 0.24) !important;
    border-color: rgba(129, 140, 248, 0.75) !important;
    color: #E0E7FF !important;
  }
  .swagger-ui .btn.authorize span {
    padding: 0 !important;
    margin: 0 !important;
    line-height: 1 !important;
    display: inline-flex !important;
    align-items: center !important;
  }
  .swagger-ui .btn.authorize svg {
    width: 14px !important;
    height: 14px !important;
    margin: 0 !important;
    flex-shrink: 0 !important;
    display: block !important;
    fill: currentColor !important;
  }
  .swagger-ui .authorization__btn svg { fill: #A5B4FC !important; }
  .swagger-ui .btn.execute {
    background: #4F46E5 !important;
    border-color: #6366F1 !important;
    color: #FFFFFF !important;
  }
  .swagger-ui .responses-inner {
    background: #0F131C !important;
    border: 1px solid rgba(255, 255, 255, 0.1) !important;
    border-radius: 10px !important;
  }
  /* Available Authorizations JWT Bearer Modal */
  .swagger-ui .dialog-ux .backdrop-ux {
    background: rgba(5, 7, 11, 0.78) !important;
    backdrop-filter: blur(8px) !important;
    -webkit-backdrop-filter: blur(8px) !important;
  }
  .swagger-ui .dialog-ux .modal-ux {
    background: #131824 !important;
    border: 1px solid rgba(255, 255, 255, 0.1) !important;
    border-radius: 12px !important;
    box-shadow: 0 24px 60px rgba(0, 0, 0, 0.75) !important;
    color: #CBD5E1 !important;
  }
  /* Eliminate white boxes inside bottom Schemas section */
  .swagger-ui section.models {
    background: #131824 !important;
    border: 1px solid rgba(255, 255, 255, 0.1) !important;
    border-radius: 12px !important;
    margin: 24px 0 40px !important;
  }
  .swagger-ui section.models.is-open h4 {
    border-bottom: 1px solid rgba(255, 255, 255, 0.1) !important;
  }
  .swagger-ui section.models h4,
  .swagger-ui section.models h4 button,
  .swagger-ui section.models button,
  .swagger-ui .model-container button,
  .swagger-ui .model-box button,
  .swagger-ui .model button,
  .swagger-ui .models-control,
  .swagger-ui .model-box-control,
  .swagger-ui .model-toggle,
  .swagger-ui .expand-methods,
  .swagger-ui .expand-operation,
  .swagger-ui button.opblock-summary-control {
    background: transparent !important;
    background-color: transparent !important;
    color: #E2E8F0 !important;
    border-color: transparent !important;
    box-shadow: none !important;
  }
  .swagger-ui section.models button:hover,
  .swagger-ui section.models button:focus,
  .swagger-ui .model-container button:hover,
  .swagger-ui .model-box button:hover,
  .swagger-ui .model-box button:focus {
    background: rgba(99, 102, 241, 0.14) !important;
    background-color: rgba(99, 102, 241, 0.14) !important;
    color: #F8FAFC !important;
  }
  .swagger-ui section.models .model-container {
    background: #0F131C !important;
    border: 1px solid rgba(255, 255, 255, 0.1) !important;
    border-radius: 8px !important;
    margin: 10px 14px !important;
    padding: 4px 6px !important;
  }
  .swagger-ui section.models .model-container:hover {
    background: #151B28 !important;
  }
  .swagger-ui .model-box {
    background: #131824 !important;
    border: 1px solid rgba(255, 255, 255, 0.1) !important;
    border-radius: 8px !important;
    padding: 12px 16px !important;
    color: #CBD5E1 !important;
  }
  /* High-Contrast Schemas Typography */
  .swagger-ui .model-title,
  .swagger-ui .model-title__text,
  .swagger-ui .model .property,
  .swagger-ui table.model tr td:first-of-type,
  .swagger-ui section.models .json-schema-2020-12__title,
  .swagger-ui section.models .json-schema-2020-12-property > button,
  .swagger-ui section.models .json-schema-2020-12-accordion__children strong {
    background: transparent !important;
    color: #F8FAFC !important;
    font-weight: 600 !important;
  }
  .swagger-ui section.models .model .property:not(.primitive),
  .swagger-ui section.models .json-schema-2020-12-property .json-schema-2020-12__title {
    color: #E2E8F0 !important;
    font-weight: 600 !important;
  }
  .swagger-ui .prop-type,
  .swagger-ui .model .prop-format,
  .swagger-ui section.models .json-schema-2020-12-core-keyword__value,
  .swagger-ui section.models .json-schema-2020-12-keyword--type,
  .swagger-ui section.models .json-schema-2020-12-keyword__value {
    color: #93C5FD !important;
  }
  .swagger-ui .model .prop-format,
  .swagger-ui section.models .json-schema-2020-12-keyword--format {
    color: #A5B4FC !important;
  }
  .swagger-ui .model-box-control,
  .swagger-ui .brace-open,
  .swagger-ui .brace-close,
  .swagger-ui .model .inner-object,
  .swagger-ui table.model tr td,
  .swagger-ui section.models .renderedMarkdown p,
  .swagger-ui section.models .model .property.primitive,
  .swagger-ui section.models .json-schema-2020-12-expand-deep-button,
  .swagger-ui section.models .json-schema-2020-12-json-viewer__name,
  .swagger-ui section.models span.model {
    background: transparent !important;
    color: #CBD5E1 !important;
  }
  .swagger-ui .model-toggle::after {
    filter: invert(0.9) !important;
  }
  .swagger-ui .dialog-ux .modal-ux-header {
    border-bottom: 1px solid rgba(255, 255, 255, 0.08) !important;
    padding: 16px 20px !important;
  }
  .swagger-ui .dialog-ux .modal-ux-header h3 {
    color: #F8FAFC !important;
    font-weight: 700 !important;
  }
  .swagger-ui .dialog-ux .modal-ux-header .close-modal svg {
    fill: #94A3B8 !important;
  }
  .swagger-ui .dialog-ux .modal-ux-content {
    padding: 18px 20px !important;
    color: #CBD5E1 !important;
  }
  .swagger-ui .dialog-ux .modal-ux-content p,
  .swagger-ui .dialog-ux .modal-ux-content label,
  .swagger-ui .dialog-ux .modal-ux-content h6 {
    color: #CBD5E1 !important;
  }
  .swagger-ui .dialog-ux .modal-ux-content h4 {
    color: #F8FAFC !important;
    font-weight: 700 !important;
  }
  .swagger-ui .dialog-ux .modal-ux .auth-container {
    border-bottom: 1px solid rgba(255, 255, 255, 0.08) !important;
    padding: 12px 0 !important;
  }
  .swagger-ui .dialog-ux .modal-ux .auth-container input,
  .swagger-ui .dialog-ux .modal-ux input[type="text"],
  .swagger-ui .dialog-ux .modal-ux input[type="password"] {
    background: #0B0E14 !important;
    border: 1px solid rgba(255, 255, 255, 0.14) !important;
    border-radius: 8px !important;
    color: #F8FAFC !important;
    padding: 9px 12px !important;
  }
  .swagger-ui .dialog-ux .modal-ux .auth-btn-wrapper {
    display: flex !important;
    gap: 10px !important;
    padding-top: 12px !important;
  }
  .swagger-ui .dialog-ux .modal-ux .btn.modal-btn {
    background: #1E293B !important;
    border: 1px solid rgba(255, 255, 255, 0.12) !important;
    color: #E2E8F0 !important;
    border-radius: 8px !important;
    padding: 8px 16px !important;
    font-weight: 600 !important;
  }
  .swagger-ui .dialog-ux .modal-ux .btn.modal-btn.auth.authorize {
    background: #6366F1 !important;
    border: 1px solid #818CF8 !important;
    color: #FFFFFF !important;
    padding: 8px 18px !important;
  }
  .swagger-ui .dialog-ux .modal-ux .btn.modal-btn.auth.authorize:hover {
    background: #4F46E5 !important;
  }
  .swagger-ui .microlight, .swagger-ui pre.microlight {
    background: #080A0F !important;
    color: #E2E8F0 !important;
    border: 1px solid rgba(255, 255, 255, 0.08) !important;
    border-radius: 8px !important;
  }
  .swagger-ui svg, .swagger-ui svg.arrow { fill: #94A3B8 !important; }
  .swagger-ui .parameter__type { color: #93C5FD !important; }
  .swagger-ui .parameter__in { color: #CBD5E1 !important; }

  /* Hide native number spinners & date indicators inside /docs */
  .swagger-ui input[type="number"]::-webkit-inner-spin-button,
  .swagger-ui input[type="number"]::-webkit-outer-spin-button {
    -webkit-appearance: none !important;
    margin: 0 !important;
  }
  .swagger-ui input[type="number"] {
    -moz-appearance: textfield !important;
    appearance: textfield !important;
  }

  /* Custom Obsidian Controls for Swagger UI /docs (React-Safe Sibling Pattern) */
  .ff-docs-native-hidden {
    position: absolute !important;
    width: 1px !important;
    height: 1px !important;
    opacity: 0 !important;
    pointer-events: none !important;
    overflow: hidden !important;
    margin: 0 !important;
    padding: 0 !important;
  }
  .ff-docs-trigger {
    display: inline-flex !important;
    align-items: center !important;
    justify-content: space-between !important;
    gap: 10px !important;
    min-width: 170px !important;
    max-width: 100% !important;
    background: #111622 !important;
    border: 1px solid rgba(255, 255, 255, 0.12) !important;
    border-radius: 8px !important;
    color: #F8FAFC !important;
    padding: 7px 12px !important;
    font-size: 0.84rem !important;
    font-family: 'Plus Jakarta Sans', sans-serif !important;
    line-height: 1.35 !important;
    cursor: pointer !important;
    transition: border-color 150ms ease, box-shadow 150ms ease, background 150ms ease !important;
  }
  .ff-docs-trigger:hover:not(:disabled) {
    border-color: rgba(255, 255, 255, 0.22) !important;
    background: #141A29 !important;
  }
  .ff-docs-trigger:focus,
  .ff-docs-trigger.is-open {
    border-color: #6366F1 !important;
    box-shadow: 0 0 0 3px rgba(99, 102, 241, 0.22) !important;
    outline: none !important;
  }
  .ff-docs-trigger .ff-docs-chev {
    transition: transform 180ms cubic-bezier(0.16, 1, 0.3, 1);
    color: #94A3B8;
    flex-shrink: 0;
  }
  .ff-docs-trigger.is-open .ff-docs-chev {
    transform: rotate(180deg);
    color: #818CF8;
  }
  .ff-docs-menu {
    position: fixed;
    z-index: 9999;
    background: rgba(19, 24, 36, 0.97);
    backdrop-filter: blur(16px);
    -webkit-backdrop-filter: blur(16px);
    border: 1px solid rgba(255, 255, 255, 0.12);
    border-radius: 10px;
    padding: 4px;
    box-shadow: 0 18px 44px rgba(0, 0, 0, 0.75);
    max-height: 260px;
    overflow-y: auto;
    display: none;
  }
  .ff-docs-menu.active { display: block; }
  .ff-docs-option {
    width: 100%;
    display: flex;
    align-items: center;
    justify-content: space-between;
    gap: 8px;
    background: transparent;
    border: none;
    border-radius: 7px;
    padding: 7px 10px;
    font-size: 0.83rem;
    color: #CBD5E1;
    text-align: left;
    cursor: pointer;
    font-family: 'Plus Jakarta Sans', sans-serif;
  }
  .ff-docs-option:hover, .ff-docs-option.is-highlighted {
    background: rgba(99, 102, 241, 0.16);
    color: #F8FAFC;
  }
  .ff-docs-option.is-selected {
    background: rgba(99, 102, 241, 0.22);
    color: #FFFFFF;
    font-weight: 600;
  }
  .ff-docs-num-steppers {
    display: inline-flex;
    align-items: stretch;
    margin-left: 6px;
    background: #182030;
    border: 1px solid rgba(255, 255, 255, 0.12);
    border-radius: 7px;
    overflow: hidden;
    vertical-align: middle;
  }
  .ff-docs-num-btn {
    width: 28px;
    height: 28px;
    border: none;
    background: transparent;
    color: #CBD5E1;
    display: inline-flex;
    align-items: center;
    justify-content: center;
    cursor: pointer;
    padding: 0;
  }
  .ff-docs-num-btn + .ff-docs-num-btn {
    border-left: 1px solid rgba(255, 255, 255, 0.1);
  }
  .ff-docs-num-btn:hover {
    background: rgba(99, 102, 241, 0.2);
    color: #F8FAFC;
  }
  .ff-docs-cal {
    position: fixed;
    z-index: 9999;
    width: 284px;
    background: rgba(19, 24, 36, 0.97);
    backdrop-filter: blur(18px);
    border: 1px solid rgba(255, 255, 255, 0.12);
    border-radius: 12px;
    padding: 14px;
    box-shadow: 0 22px 50px rgba(0, 0, 0, 0.78);
    color: #F8FAFC;
    display: none;
    font-family: 'Plus Jakarta Sans', sans-serif;
  }
  .ff-docs-cal.active { display: block; }
  .ff-docs-cal-grid {
    display: grid;
    grid-template-columns: repeat(7, 1fr);
    gap: 3px;
  }
  .ff-docs-cal-day {
    height: 31px;
    border-radius: 7px;
    border: 1px solid transparent;
    background: transparent;
    color: #E2E8F0;
    font-family: 'JetBrains Mono', monospace;
    font-size: 0.78rem;
    cursor: pointer;
    display: inline-flex;
    align-items: center;
    justify-content: center;
  }
  .ff-docs-cal-day:hover { background: rgba(99, 102, 241, 0.18); color: #fff; }
  .ff-docs-cal-day.is-outside { color: #64748B; opacity: 0.5; }
  .ff-docs-cal-day.is-today:not(.is-selected) { border-color: rgba(129, 140, 248, 0.7); color: #A5B4FC; font-weight: 700; }
  .ff-docs-cal-day.is-selected { background: #6366F1; color: #fff; font-weight: 700; }
</style>
<script>
(function() {
  const nativeSelectSetter = Object.getOwnPropertyDescriptor(HTMLSelectElement.prototype, "value")?.set;
  const nativeInputSetter = Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, "value")?.set;

  let menuEl = null;
  let activeSelect = null;
  let activeHighlightIdx = -1;
  let calEl = null;
  let activeDateInp = null;
  let calYear = new Date().getFullYear();
  let calMonth = new Date().getMonth();

  function triggerReactValue(el, newVal) {
    if (el.tagName === "SELECT" && nativeSelectSetter) {
      nativeSelectSetter.call(el, newVal);
    } else if (el.tagName === "INPUT" && nativeInputSetter) {
      nativeInputSetter.call(el, newVal);
    } else {
      el.value = newVal;
    }
    el.dispatchEvent(new Event("input", { bubbles: true }));
    el.dispatchEvent(new Event("change", { bubbles: true }));
  }

  function posPopover(pop, anchor, minW) {
    const r = anchor.getBoundingClientRect();
    const w = Math.max(r.width, minW);
    pop.style.minWidth = w + "px";
    if (pop === menuEl) pop.style.width = w + "px";
    const vw = window.innerWidth, vh = window.innerHeight;
    let left = r.left;
    const pr = pop.getBoundingClientRect();
    if (left + (pr.width || w) > vw - 12) left = Math.max(12, vw - (pr.width || w) - 12);
    let top = r.bottom + 6;
    if (top + (pr.height || 240) > vh - 12 && r.top > 260) top = Math.max(12, r.top - (pr.height || 240) - 6);
    pop.style.left = left + "px";
    pop.style.top = top + "px";
  }

  function closeMenu(focusBack) {
    if (activeSelect && activeSelect._ffTrigger) {
      activeSelect._ffTrigger.classList.remove("is-open");
      activeSelect._ffTrigger.setAttribute("aria-expanded", "false");
      if (focusBack) activeSelect._ffTrigger.focus({ preventScroll: true });
    }
    if (menuEl) menuEl.classList.remove("active");
    activeSelect = null;
    activeHighlightIdx = -1;
  }

  function closeCal(focusBack) {
    if (activeDateInp && activeDateInp._ffTrigger) {
      activeDateInp._ffTrigger.classList.remove("is-open");
      if (focusBack) activeDateInp._ffTrigger.focus({ preventScroll: true });
    }
    if (calEl) calEl.classList.remove("active");
    activeDateInp = null;
  }

  function openSelectMenu(sel) {
    if (!sel || sel.disabled) return;
    const same = activeSelect === sel && menuEl && menuEl.classList.contains("active");
    closeCal(false);
    closeMenu(false);
    if (same) return;
    if (!menuEl) {
      menuEl = document.createElement("div");
      menuEl.id = "ff-docs-select-menu";
      menuEl.className = "ff-docs-menu";
      menuEl.setAttribute("role", "listbox");
      document.body.appendChild(menuEl);
    }
    activeSelect = sel;
    const opts = Array.from(sel.options || []);
    activeHighlightIdx = opts.findIndex(o => o.value === sel.value);
    menuEl.innerHTML = "";
    opts.forEach((opt, i) => {
      const btn = document.createElement("button");
      btn.type = "button";
      btn.className = "ff-docs-option" + (opt.value === sel.value ? " is-selected" : "") + (i === activeHighlightIdx ? " is-highlighted" : "");
      btn.disabled = opt.disabled;
      const lbl = document.createElement("span");
      lbl.textContent = opt.textContent || opt.label || "";
      btn.appendChild(lbl);
      if (opt.value === sel.value) {
        btn.insertAdjacentHTML("beforeend", `<svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="#818CF8" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round"><polyline points="20 6 9 17 4 12"/></svg>`);
      }
      btn.addEventListener("mouseenter", () => {
        activeHighlightIdx = i;
        menuEl.querySelectorAll(".ff-docs-option").forEach((el, j) => el.classList.toggle("is-highlighted", j === i));
      });
      btn.addEventListener("click", (e) => {
        e.stopPropagation();
        if (opt.disabled) return;
        triggerReactValue(sel, opt.value);
        if (sel._ffSync) sel._ffSync();
        closeMenu(true);
      });
      menuEl.appendChild(btn);
    });
    menuEl.classList.add("active");
    if (sel._ffTrigger) {
      sel._ffTrigger.classList.add("is-open");
      sel._ffTrigger.setAttribute("aria-expanded", "true");
      posPopover(menuEl, sel._ffTrigger, 180);
    }
  }

  function enhanceDocsSelect(sel) {
    if (!sel || sel.dataset.ffDocsEnhanced === "1") return;
    sel.dataset.ffDocsEnhanced = "1";
    sel.classList.add("ff-docs-native-hidden");
    sel.setAttribute("tabindex", "-1");

    const trigger = document.createElement("button");
    trigger.type = "button";
    trigger.className = "ff-docs-trigger";
    trigger.setAttribute("aria-haspopup", "listbox");
    trigger.setAttribute("aria-expanded", "false");
    trigger._ffSourceSelect = sel;

    const lbl = document.createElement("span");
    lbl.style.cssText = "overflow:hidden; text-overflow:ellipsis; white-space:nowrap;";
    trigger.appendChild(lbl);
    trigger.insertAdjacentHTML("beforeend", `<svg class="ff-docs-chev" width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><polyline points="6 9 12 15 18 9"/></svg>`);
    sel.insertAdjacentElement("afterend", trigger);
    sel._ffTrigger = trigger;

    const sync = () => {
      const opt = Array.from(sel.options || []).find(o => o.value === sel.value) || sel.options[sel.selectedIndex];
      lbl.textContent = opt ? (opt.textContent || opt.label || "") : "Select option";
      trigger.disabled = Boolean(sel.disabled);
    };
    sel._ffSync = sync;
    sync();

    trigger.addEventListener("click", (e) => { e.stopPropagation(); openSelectMenu(sel); });
    trigger.addEventListener("keydown", (e) => {
      const open = activeSelect === sel && menuEl && menuEl.classList.contains("active");
      if (e.key === "ArrowDown" || e.key === "ArrowUp") {
        e.preventDefault();
        if (!open) { openSelectMenu(sel); return; }
        const items = Array.from(menuEl.querySelectorAll(".ff-docs-option"));
        if (!items.length) return;
        activeHighlightIdx = (activeHighlightIdx + (e.key === "ArrowDown" ? 1 : -1) + items.length) % items.length;
        items.forEach((b, i) => b.classList.toggle("is-highlighted", i === activeHighlightIdx));
      } else if (e.key === "Enter" || e.key === " ") {
        e.preventDefault();
        if (open) {
          const picked = menuEl.querySelectorAll(".ff-docs-option")[activeHighlightIdx];
          if (picked) picked.click(); else closeMenu(true);
        } else openSelectMenu(sel);
      } else if (e.key === "Escape" && open) {
        e.preventDefault(); closeMenu(true);
      }
    });
    sel.addEventListener("change", sync);
    new MutationObserver(sync).observe(sel, { childList: true, subtree: true, attributes: true, attributeFilter: ["disabled"] });
  }

  function renderDocsCal(inp) {
    if (!calEl) {
      calEl = document.createElement("div");
      calEl.id = "ff-docs-datepicker";
      calEl.className = "ff-docs-cal";
      calEl.addEventListener("click", (e) => e.stopPropagation());
      document.body.appendChild(calEl);
    }
    const months = ["January","February","March","April","May","June","July","August","September","October","November","December"];
    const toIso = (d) => `${d.getFullYear()}-${String(d.getMonth()+1).padStart(2,"0")}-${String(d.getDate()).padStart(2,"0")}`;
    const todayIso = toIso(new Date());
    const mode = (inp.type || "date").toLowerCase();
    const isTime = mode === "time";
    const isDT = mode === "datetime-local";
    const selDate = isDT ? (inp.value || "").split("T")[0] : (mode === "date" ? inp.value : "");
    calEl.innerHTML = "";

    if (!isTime) {
      const hdr = document.createElement("div");
      hdr.style.cssText = "display:flex;align-items:center;justify-content:space-between;gap:4px;margin-bottom:10px;";
      const nav = (txt, delta) => {
        const b = document.createElement("button");
        b.type = "button"; b.innerHTML = txt;
        b.style.cssText = "width:26px;height:26px;border-radius:6px;border:1px solid rgba(255,255,255,0.1);background:#182030;color:#CBD5E1;cursor:pointer;";
        b.onclick = () => { const s = new Date(calYear, calMonth + delta, 1); calYear = s.getFullYear(); calMonth = s.getMonth(); renderDocsCal(inp); };
        return b;
      };
      const t = document.createElement("div");
      t.style.cssText = "font-weight:700;font-size:0.86rem;flex:1;text-align:center;";
      t.textContent = `${months[calMonth]} ${calYear}`;
      hdr.append(nav("&laquo;", -12), nav("&lsaquo;", -1), t, nav("&rsaquo;", 1), nav("&raquo;", 12));
      calEl.appendChild(hdr);

      const wk = document.createElement("div");
      wk.className = "ff-docs-cal-grid";
      wk.style.marginBottom = "4px";
      ["Su","Mo","Tu","We","Th","Fr","Sa"].forEach(w => {
        const c = document.createElement("div");
        c.style.cssText = "text-align:center;font-size:0.66rem;color:#64748B;font-family:'JetBrains Mono',monospace;";
        c.textContent = w; wk.appendChild(c);
      });
      calEl.appendChild(wk);

      const grid = document.createElement("div");
      grid.className = "ff-docs-cal-grid";
      const first = new Date(calYear, calMonth, 1);
      const start = new Date(calYear, calMonth, 1 - first.getDay());
      for (let i = 0; i < 42; i++) {
        const d = new Date(start.getFullYear(), start.getMonth(), start.getDate() + i);
        const iso = toIso(d);
        const b = document.createElement("button");
        b.type = "button";
        b.className = "ff-docs-cal-day" + (d.getMonth() !== calMonth ? " is-outside" : "") + (iso === todayIso ? " is-today" : "") + (iso === selDate ? " is-selected" : "");
        b.textContent = String(d.getDate());
        b.onclick = () => {
          const val = isDT ? `${iso}T${(inp.value.split("T")[1] || "09:00").slice(0,5)}` : iso;
          triggerReactValue(inp, val);
          if (inp._ffSync) inp._ffSync();
          closeCal(true);
        };
        grid.appendChild(b);
      }
      calEl.appendChild(grid);
    }

    const ftr = document.createElement("div");
    ftr.style.cssText = "display:flex;justify-content:space-between;padding-top:10px;margin-top:10px;border-top:1px solid rgba(255,255,255,0.08);";
    const mkAct = (label, primary, fn) => {
      const b = document.createElement("button");
      b.type = "button"; b.textContent = label;
      b.style.cssText = primary
        ? "background:rgba(99,102,241,0.16);border:1px solid rgba(99,102,241,0.4);color:#A5B4FC;border-radius:7px;padding:4px 10px;font-size:0.75rem;font-weight:600;cursor:pointer;"
        : "background:#182030;border:1px solid rgba(255,255,255,0.1);color:#CBD5E1;border-radius:7px;padding:4px 10px;font-size:0.75rem;font-weight:600;cursor:pointer;";
      b.onclick = fn;
      return b;
    };
    ftr.append(
      mkAct("Clear", false, () => { triggerReactValue(inp, ""); if (inp._ffSync) inp._ffSync(); closeCal(true); }),
      mkAct(isTime || isDT ? "Now" : "Today", true, () => {
        const n = new Date();
        const tStr = `${String(n.getHours()).padStart(2,"0")}:${String(n.getMinutes()).padStart(2,"0")}`;
        triggerReactValue(inp, isTime ? tStr : (isDT ? `${todayIso}T${tStr}` : todayIso));
        if (inp._ffSync) inp._ffSync();
        closeCal(true);
      })
    );
    calEl.appendChild(ftr);
  }

  function enhanceDocsDate(inp) {
    if (!inp || inp.dataset.ffDocsEnhanced === "1") return;
    inp.dataset.ffDocsEnhanced = "1";
    inp.classList.add("ff-docs-native-hidden");
    const trigger = document.createElement("button");
    trigger.type = "button";
    trigger.className = "ff-docs-trigger";
    trigger._ffSourceDate = inp;
    const lbl = document.createElement("span");
    lbl.style.fontFamily = "'JetBrains Mono', monospace";
    trigger.appendChild(lbl);
    trigger.insertAdjacentHTML("beforeend", `<svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="#94A3B8" stroke-width="1.8"><rect x="3" y="4" width="18" height="18" rx="2"/><line x1="16" y1="2" x2="16" y2="6"/><line x1="8" y1="2" x2="8" y2="6"/><line x1="3" y1="10" x2="21" y2="10"/></svg>`);
    inp.insertAdjacentElement("afterend", trigger);
    inp._ffTrigger = trigger;
    const sync = () => { lbl.textContent = inp.value ? inp.value.replace("T", " ") : (inp.type === "time" ? "HH:MM" : "YYYY-MM-DD"); };
    inp._ffSync = sync;
    sync();
    trigger.onclick = (e) => {
      e.stopPropagation();
      const same = activeDateInp === inp && calEl && calEl.classList.contains("active");
      closeMenu(false); closeCal(false);
      if (same) return;
      activeDateInp = inp;
      renderDocsCal(inp);
      calEl.classList.add("active");
      trigger.classList.add("is-open");
      posPopover(calEl, trigger, 284);
    };
    inp.addEventListener("change", sync);
  }

  function enhanceDocsNumber(inp) {
    if (!inp || inp.dataset.ffDocsEnhanced === "1") return;
    inp.dataset.ffDocsEnhanced = "1";
    const stepBox = document.createElement("span");
    stepBox.className = "ff-docs-num-steppers";
    stepBox._ffSourceNumber = inp;
    const mkBtn = (dir, svg) => {
      const b = document.createElement("button");
      b.type = "button"; b.className = "ff-docs-num-btn";
      b.innerHTML = svg;
      b.onclick = (e) => {
        e.preventDefault(); e.stopPropagation();
        if (inp.disabled || inp.readOnly) return;
        const step = parseFloat(inp.step) || 1;
        const min = inp.min !== "" ? parseFloat(inp.min) : -Infinity;
        const max = inp.max !== "" ? parseFloat(inp.max) : Infinity;
        const cur = parseFloat(inp.value);
        let next = Number.isNaN(cur) ? (dir > 0 ? (Number.isFinite(min) ? min : 1) : (Number.isFinite(min) ? min : 0)) : cur + dir * step;
        if (next < min) next = min;
        if (next > max) next = max;
        triggerReactValue(inp, String(Number(next.toFixed(6))));
      };
      return b;
    };
    stepBox.append(
      mkBtn(-1, `<svg width="12" height="12" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.2"><line x1="5" y1="12" x2="19" y2="12"/></svg>`),
      mkBtn(1, `<svg width="12" height="12" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.2"><line x1="12" y1="5" x2="12" y2="19"/><line x1="5" y1="12" x2="19" y2="12"/></svg>`)
    );
    inp.insertAdjacentElement("afterend", stepBox);
  }

  function scanDocs(root) {
    if (!root || !root.querySelectorAll) return;
    root.querySelectorAll('select:not([data-ff-docs-enhanced="1"])').forEach(enhanceDocsSelect);
    root.querySelectorAll('input[type="date"]:not([data-ff-docs-enhanced="1"]), input[type="time"]:not([data-ff-docs-enhanced="1"]), input[type="datetime-local"]:not([data-ff-docs-enhanced="1"])').forEach(enhanceDocsDate);
    root.querySelectorAll('input[type="number"]:not([data-ff-docs-enhanced="1"])').forEach(enhanceDocsNumber);
  }

  window.addEventListener("DOMContentLoaded", () => {
    scanDocs(document);
    new MutationObserver((muts) => {
      muts.forEach(m => {
        m.removedNodes.forEach(n => {
          if (n._ffTrigger && n._ffTrigger.parentNode) n._ffTrigger.remove();
        });
        m.addedNodes.forEach(n => {
          if (n.nodeType !== 1) return;
          if (n.matches) {
            if (n.matches('select')) enhanceDocsSelect(n);
            else if (n.matches('input[type="date"], input[type="time"], input[type="datetime-local"]')) enhanceDocsDate(n);
            else if (n.matches('input[type="number"]')) enhanceDocsNumber(n);
          }
          scanDocs(n);
        });
      });
    }).observe(document.body, { childList: true, subtree: true });

    document.addEventListener("click", (e) => {
      if (activeSelect && menuEl && !menuEl.contains(e.target) && !activeSelect._ffTrigger?.contains(e.target)) closeMenu(false);
      if (activeDateInp && calEl && !calEl.contains(e.target) && !activeDateInp._ffTrigger?.contains(e.target)) closeCal(false);
    });
    window.addEventListener("keydown", (e) => {
      if (e.key === "Escape") { closeMenu(true); closeCal(true); }
    });
  });
})();
</script>
"""


@app.get("/docs", include_in_schema=False)
async def custom_swagger_ui_html() -> HTMLResponse:
    """Serve Swagger UI styled with FormFlow's Obsidian-Slate dark theme and favicon."""
    base_resp = get_swagger_ui_html(
        openapi_url=app.openapi_url or "/api/v1/openapi.json",
        title="FormFlow — API Docs",
        swagger_favicon_url=SWAGGER_FAVICON_DATA_URI,
    )
    svg_icon_tag = f'<link rel="icon" type="image/svg+xml" href="{SWAGGER_FAVICON_DATA_URI}">'
    html_str = base_resp.body.decode("utf-8").replace("</head>", f"{svg_icon_tag}{SWAGGER_OBSIDIAN_THEME}</head>")
    return HTMLResponse(content=html_str, status_code=200)

@app.exception_handler(AppAPIError)
async def handle_app_api_error(request: Request, exc: AppAPIError) -> JSONResponse:
    return app_error_response(exc)


def _get_allowed_origins() -> set[str]:
    base = settings.APP_BASE_URL
    parsed = urlsplit(base)
    allowed: set[str] = set()
    if parsed.scheme and parsed.netloc:
        allowed.add(f"{parsed.scheme}://{parsed.netloc}")
    if parsed.hostname in ("127.0.0.1", "localhost"):
        allowed.update(
            {
                "http://127.0.0.1:8787",
                "http://localhost:8787",
                "http://127.0.0.1:8000",
                "http://localhost:8000",
            }
        )
    return allowed


def _security_csp_for_path(path: str) -> str:
    if path in ("/docs", "/redoc"):
        return (
            "default-src 'self'; "
            "script-src 'self' 'unsafe-inline' https://cdn.jsdelivr.net; "
            "style-src 'self' 'unsafe-inline' https://cdn.jsdelivr.net https://fonts.googleapis.com; "
            "font-src 'self' https://fonts.gstatic.com data:; "
            "img-src 'self' data: blob:; "
            "connect-src 'self'; "
            "frame-ancestors 'none'; "
            "base-uri 'self'"
        )
    return (
        "default-src 'self'; "
        "script-src 'self' 'unsafe-inline' https://cdn.jsdelivr.net; "
        "style-src 'self' 'unsafe-inline' https://fonts.googleapis.com; "
        "font-src 'self' https://fonts.gstatic.com data:; "
        "img-src 'self' data: blob: https:; "
        "connect-src 'self'; "
        "frame-ancestors 'none'; "
        "base-uri 'self'; "
        "form-action 'self'"
    )


class SecurityAndCORSMiddleware:
    """Enforces strict Origin CORS allowlist and attaches security response headers."""

    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope.get("type") != "http":
            await self.app(scope, receive, send)
            return

        path = scope.get("path", "")
        method = (scope.get("method") or "GET").upper()
        req_headers = {
            k.decode("latin-1").lower(): v.decode("latin-1")
            for k, v in (scope.get("headers") or [])
        }
        origin = req_headers.get("origin")
        allowed_origins = _get_allowed_origins()
        origin_allowed = bool(origin and origin in allowed_origins)
        csp = _security_csp_for_path(path)

        if method == "OPTIONS" and origin:
            if not origin_allowed:
                resp = JSONResponse(
                    status_code=403,
                    content={
                        "ok": False,
                        "code": "cors_origin_denied",
                        "message": "Origin is not permitted by CORS policy.",
                        "retry_after": None,
                    },
                    headers={
                        "Vary": "Origin",
                        "X-Content-Type-Options": "nosniff",
                        "X-Frame-Options": "DENY",
                        "Referrer-Policy": "strict-origin-when-cross-origin",
                        "Content-Security-Policy": csp,
                    },
                )
                await resp(scope, receive, send)
                return

            preflight_headers = {
                "Access-Control-Allow-Origin": origin,
                "Access-Control-Allow-Credentials": "true",
                "Access-Control-Allow-Methods": "GET, POST, PUT, PATCH, DELETE, OPTIONS",
                "Access-Control-Allow-Headers": "Authorization, Content-Type",
                "Access-Control-Max-Age": "600",
                "Vary": "Origin",
                "X-Content-Type-Options": "nosniff",
                "X-Frame-Options": "DENY",
                "Referrer-Policy": "strict-origin-when-cross-origin",
                "Content-Security-Policy": csp,
            }
            resp = Response(status_code=204, headers=preflight_headers)
            await resp(scope, receive, send)
            return

        async def send_with_security_headers(message):
            if message.get("type") == "http.response.start":
                headers_list = list(message.get("headers") or [])
                existing_keys = {k.lower() for k, _ in headers_list}

                def _add_header(name: bytes, value: str) -> None:
                    if name.lower() not in existing_keys:
                        headers_list.append((name, value.encode("latin-1")))
                        existing_keys.add(name.lower())

                _add_header(b"vary", "Origin")
                if origin_allowed and origin:
                    _add_header(b"access-control-allow-origin", origin)
                    _add_header(b"access-control-allow-credentials", "true")
                _add_header(b"x-content-type-options", "nosniff")
                _add_header(b"x-frame-options", "DENY")
                _add_header(b"referrer-policy", "strict-origin-when-cross-origin")
                _add_header(b"permissions-policy", "camera=(), microphone=(), geolocation=()")
                _add_header(b"content-security-policy", csp)
                message["headers"] = headers_list
            await send(message)

        await self.app(scope, receive, send_with_security_headers)


class WorkerEnvMiddleware:
    """Pure ASGI middleware that binds request.scope['env'] per request without BaseHTTPMiddleware overhead."""

    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope.get("type") in ("http", "websocket"):
            token = set_request_env(scope.get("env"))
            try:
                await self.app(scope, receive, send)
            finally:
                reset_request_env(token)
        else:
            await self.app(scope, receive, send)


app.add_middleware(SecurityAndCORSMiddleware)
app.add_middleware(WorkerEnvMiddleware)


_FRONTEND_DIR = Path(__file__).resolve().parent.parent / "frontend"


def _guess_static_media_type(clean_path: str) -> str:
    lower = clean_path.lower()
    if lower == "/" or lower.endswith(".html"):
        return "text/html; charset=utf-8"
    if lower.endswith(".png"):
        return "image/png"
    if lower.endswith(".svg"):
        return "image/svg+xml"
    if lower.endswith(".ico"):
        return "image/x-icon"
    return "application/octet-stream"


async def _fetch_static_asset(request: Request, asset_path: str) -> Response:
    clean_path = "/" if asset_path in ("", "/", "/index.html") else (
        asset_path if asset_path.startswith("/") else f"/{asset_path}"
    )
    env = request.scope.get("env")
    assets = getattr(env, "ASSETS", None) if env is not None else None
    if assets is None:
        rel_name = "index.html" if clean_path == "/" else clean_path.lstrip("/")
        try:
            candidate = (_FRONTEND_DIR / rel_name).resolve()
            frontend_root = _FRONTEND_DIR.resolve()
            if frontend_root not in candidate.parents and candidate != frontend_root:
                return Response(content="Not found.", status_code=404)
            if not candidate.is_file():
                return Response(content="Not found.", status_code=404)
            return Response(
                content=candidate.read_bytes(),
                status_code=200,
                media_type=_guess_static_media_type(clean_path),
            )
        except Exception:
            return Response(content="Static assets binding unavailable.", status_code=503)

    base_origin = f"{request.url.scheme or 'https'}://{request.url.netloc or 'assets.local'}"
    resp = await assets.fetch(f"{base_origin}{clean_path}")
    for _ in range(3):
        if int(resp.status) not in (301, 302, 307, 308):
            break
        loc = resp.headers.get("location")
        if not loc or type(loc).__name__ in ("JsNull", "JsUndefined"):
            break
        loc_str = str(loc)
        next_url = loc_str if loc_str.startswith("http") else f"{base_origin}{loc_str}"
        resp = await assets.fetch(next_url)

    arr_buf = await resp.arrayBuffer()
    if isinstance(arr_buf, (bytes, bytearray)):
        body = bytes(arr_buf)
    elif hasattr(arr_buf, "to_bytes"):
        body = arr_buf.to_bytes()
    else:
        import js

        body = bytes(js.Uint8Array.new(arr_buf).to_py())

    ct_raw = resp.headers.get("content-type")
    content_type = (
        None
        if (ct_raw is None or type(ct_raw).__name__ in ("JsNull", "JsUndefined"))
        else str(ct_raw)
    )
    if not content_type:
        content_type = _guess_static_media_type(clean_path)

    return Response(content=body, status_code=int(resp.status), media_type=content_type)


@app.get("/", include_in_schema=False)
async def serve_public_home(request: Request) -> Response:
    return await _fetch_static_asset(request, "/home.html")


@app.get("/privacy", include_in_schema=False)
@app.get("/privacy/", include_in_schema=False)
async def serve_privacy_policy(request: Request) -> Response:
    return await _fetch_static_asset(request, "/privacy.html")


@app.get("/terms", include_in_schema=False)
@app.get("/terms/", include_in_schema=False)
async def serve_terms_of_service(request: Request) -> Response:
    return await _fetch_static_asset(request, "/terms.html")


@app.get("/logo.png", include_in_schema=False)
async def serve_logo_png(request: Request) -> Response:
    return await _fetch_static_asset(request, "/logo.png")


@app.get("/login", include_in_schema=False)
@app.get("/login/", include_in_schema=False)
async def serve_login_page(request: Request) -> Response:
    return await _fetch_static_asset(request, "/")


@app.get("/app", include_in_schema=False)
@app.get("/app/", include_in_schema=False)
async def serve_app_root(request: Request) -> Response:
    return await _fetch_static_asset(request, "/")


@app.get("/app/{asset_path:path}", include_in_schema=False)
async def serve_app_asset(asset_path: str, request: Request) -> Response:
    return await _fetch_static_asset(request, f"/{asset_path}")


@app.get("/favicon.ico", include_in_schema=False)
async def serve_favicon(request: Request) -> Response:
    """Serve the FormFlow SVG logo for browser favicon requests."""
    resp = await _fetch_static_asset(request, "/logo.svg")
    if resp.status_code == 200:
        return resp
    return Response(status_code=204)


@app.get("/public/{slug}", include_in_schema=False)
async def serve_public_form_page(slug: str, request: Request):
    """Serve the public form page for direct clean URLs, or JSON schema if requested by API clients."""
    accept = request.headers.get("accept", "")
    if "text/html" not in accept and "application/json" in accept:
        from app.db.d1 import D1Database
        from app.services.form_service import form_service

        env = request.scope.get("env")
        return await form_service.get_public_form_by_slug(D1Database(env.DB), slug)

    return await _fetch_static_asset(request, "/")


# Mount API v1 router under /api/v1, /api/auth for clean auth paths, and root fallback
app.include_router(api_router, prefix=settings.API_V1_STR)
app.include_router(auth_endpoints.router, prefix="/api", include_in_schema=False)
app.include_router(api_router, prefix="", include_in_schema=False)



@app.get("/api/info", tags=["Root"])
def root_status():
    """
    Root status endpoint providing welcome metadata and fast navigation links.
    """
    return {
        "project": settings.APP_NAME,
        "version": settings.APP_VERSION,
        "environment": settings.APP_ENV,
        "status": "online",
        "web_application": "/app",
        "documentation": {
            "swagger_ui": "/docs",
            "redoc": "/redoc",
            "openapi_json": f"{settings.API_V1_STR}/openapi.json"
        },
        "health_checks": {
            "app_health": f"{settings.API_V1_STR}/health",
            "db_health": f"{settings.API_V1_STR}/health/db"
        }
    }
