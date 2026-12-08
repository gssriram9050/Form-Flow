"""
API Version 1 Router Aggregator.

Consolidates all v1 endpoint routers into a unified APIRouter.
"""
from fastapi import APIRouter
from app.core.config import settings
from app.api.v1.endpoints import health, auth, forms, public, files, responses

api_router = APIRouter()

# Mount health diagnostics router
api_router.include_router(health.router, tags=["Health & Diagnostics"])

# Mount user authentication router
api_router.include_router(auth.router)

# Mount form management and versioning router
api_router.include_router(forms.router)

# Mount response export, inspection, bulk deletion, and retention router
api_router.include_router(responses.router)

# Mount public form access and submission router
api_router.include_router(public.router)

# Mount file upload and secure download router
api_router.include_router(files.router)

# Mount Developer Database Viewer router ONLY when DEBUG is enabled
if settings.DEBUG:
    from app.api.v1.endpoints import dev_viewer
    api_router.include_router(
        dev_viewer.router,
        prefix="/dev",
        tags=["Developer Database Viewer"]
    )
