"""
Database Session Management.

Configures the SQLAlchemy engine with connection pooling and exposes a context-managed
`get_db` dependency generator for FastAPI endpoints.
"""
from typing import Generator
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker, Session
from app.core.config import settings

# Create the SQLAlchemy Engine instance configured for PostgreSQL
engine = create_engine(
    settings.SQLALCHEMY_DATABASE_URI,
    echo=settings.DB_ECHO,
    pool_size=settings.DB_POOL_SIZE,
    max_overflow=settings.DB_MAX_OVERFLOW,
    pool_timeout=settings.DB_POOL_TIMEOUT,
    pool_recycle=settings.DB_POOL_RECYCLE,
    pool_pre_ping=True,  # Actively verifies connection validity before checkout
)

# Create a customized Session class bound to our engine
SessionLocal = sessionmaker(
    autocommit=False,
    autoflush=False,
    bind=engine,
    class_=Session
)


def get_db() -> Generator[Session, None, None]:
    """
    FastAPI dependency that provides a database session per request.
    
    Yields:
        Session: An active SQLAlchemy database session.
        
    Ensures:
        Session is closed cleanly after the request finishes, returning the
        underlying connection to the connection pool.
    """
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()
