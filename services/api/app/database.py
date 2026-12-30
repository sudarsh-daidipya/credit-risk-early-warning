"""SQLAlchemy database layer (SQLite local dev/CI -> Neon Serverless PostgreSQL prod)."""
from __future__ import annotations

from pathlib import Path
from typing import Generator

from sqlalchemy import create_engine
from sqlalchemy.orm import DeclarativeBase, Session, sessionmaker


class Base(DeclarativeBase):
    pass


def normalize_database_url(database_url: str) -> str:
    """Normalize Postgres URLs to psycopg v3 and fail closed on unsupported schemes."""
    raw = (database_url or "").strip()
    if not raw:
        raise ValueError("DATABASE_URL must not be empty.")
    if raw.startswith("postgres://"):
        return "postgresql+psycopg://" + raw[len("postgres://") :]
    if raw.startswith("postgresql://"):
        return "postgresql+psycopg://" + raw[len("postgresql://") :]
    if raw.startswith("postgresql+psycopg://") or raw.startswith("sqlite:///") or raw == "sqlite://":
        return raw
    raise ValueError("Unsupported DATABASE_URL scheme. Expected sqlite:/// or postgresql://.")


def build_engine(database_url: str):
    normalized = normalize_database_url(database_url)
    if normalized.startswith("sqlite:///"):
        db_file = normalized.replace("sqlite:///", "", 1)
        if db_file and db_file != ":memory:":
            Path(db_file).parent.mkdir(parents=True, exist_ok=True)
        return create_engine(normalized, connect_args={"check_same_thread": False}, future=True)
    if normalized == "sqlite://":
        return create_engine(normalized, connect_args={"check_same_thread": False}, future=True)
    return create_engine(
        normalized,
        pool_pre_ping=True,
        pool_recycle=300,
        connect_args={"connect_timeout": 10},
        future=True,
    )


def make_session_factory(engine):
    return sessionmaker(bind=engine, autoflush=False, autocommit=False, future=True)


def get_db_dependency(session_factory):
    def _get_db() -> Generator[Session, None, None]:
        db = session_factory()
        try:
            yield db
        finally:
            db.close()

    return _get_db
