"""
SQLAlchemy Declarative Base Definition.

All database models inherit from Base.
This file acts as the central registry importing all models so that
Alembic can automatically detect schema changes for migrations.
"""
from sqlalchemy.orm import DeclarativeBase


class Base(DeclarativeBase):
    """Base class for all SQLAlchemy declarative models."""
    pass


# ==============================================================================
# Central Model Registry for Alembic autogenerate
# ==============================================================================
# Core Base & Metadata Models
from app.models.base_model import TimeStampedModel, BaseUUIDModel  # noqa: E402, F401
from app.models.system_metadata import SystemMetadata  # noqa: E402, F401

# Domain Models
from app.models.user import User  # noqa: E402, F401
from app.models.form import Form  # noqa: E402, F401
from app.models.form_version import FormVersion  # noqa: E402, F401
from app.models.field import Field  # noqa: E402, F401
from app.models.field_option import FieldOption  # noqa: E402, F401
from app.models.conditional_rule import ConditionalRule  # noqa: E402, F401
from app.models.submission import Submission  # noqa: E402, F401
from app.models.response_value import ResponseValue  # noqa: E402, F401
from app.models.uploaded_file import UploadedFile  # noqa: E402, F401
from app.models.audit_log import AuditLog  # noqa: E402, F401
