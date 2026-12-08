"""
Health Check and Diagnostics Schemas.

Pydantic models representing standardized health check responses for the API
and the connected PostgreSQL database.
"""
from datetime import datetime
from typing import Optional, Dict, Any
from pydantic import BaseModel, Field


class HealthResponse(BaseModel):
    """Basic application liveness schema."""
    status: str = Field(..., description="Application operational status", examples=["healthy"])
    app_name: str = Field(..., description="Name of the application")
    version: str = Field(..., description="Application release version")
    environment: str = Field(..., description="Execution environment (development, production, etc.)")
    timestamp: datetime = Field(..., description="Server UTC timestamp of the check")


class DatabaseHealthResponse(BaseModel):
    """Database connectivity health and diagnostic schema."""
    status: str = Field(..., description="Database connection status: 'connected' or 'disconnected'")
    database_type: str = Field(..., description="Dialect name (e.g. postgresql)")
    database_name: str = Field(..., description="Connected database name")
    server_version: Optional[str] = Field(None, description="PostgreSQL database engine version")
    latency_ms: Optional[float] = Field(None, description="Round-trip query latency in milliseconds")
    details: Optional[Dict[str, Any]] = Field(default_factory=dict, description="Additional connection attributes")
    error: Optional[str] = Field(None, description="Error message if the connection failed")
