"""
API Version 1 Router Aggregator.
"""
from fastapi import APIRouter
from app.api.v1.endpoints import health, auth, forms, public, files, responses

api_router = APIRouter()
api_router.include_router(health.router, tags=["Health & Diagnostics"])
api_router.include_router(auth.router)
api_router.include_router(forms.router)
api_router.include_router(responses.router)
api_router.include_router(public.router)
api_router.include_router(files.router)
