from __future__ import annotations

from collections.abc import Generator
from sqlalchemy import create_engine, inspect, text
from sqlalchemy.orm import DeclarativeBase, Session, sessionmaker

from .config import settings


class Base(DeclarativeBase):
    pass


def build_engine(url: str | None = None):
    db_url = url or settings.effective_database_url
    connect_args = {"check_same_thread": False} if db_url.startswith("sqlite") else {}
    return create_engine(db_url, connect_args=connect_args, future=True)


engine = build_engine()
SessionLocal = sessionmaker(bind=engine, autoflush=False, autocommit=False, expire_on_commit=False)


def _ensure_action_dispatch_columns(target_engine) -> None:
    """Idempotent lightweight migration for approval_actions dispatch columns."""
    inspector = inspect(target_engine)
    if not inspector.has_table("approval_actions"):
        return
    existing = {col["name"] for col in inspector.get_columns("approval_actions")}
    is_pg = target_engine.dialect.name == "postgresql"
    dt_type = "TIMESTAMPTZ" if is_pg else "DATETIME"
    additions: list[tuple[str, str]] = [
        ("dispatch_status", "VARCHAR(24) NOT NULL DEFAULT 'none'"),
        ("dispatch_runner", "VARCHAR(120) NOT NULL DEFAULT ''"),
        ("dispatch_conversation_id", "VARCHAR(120) NOT NULL DEFAULT ''"),
        ("execution_result", "TEXT NOT NULL DEFAULT ''"),
        ("execution_url", "VARCHAR(300) NOT NULL DEFAULT ''"),
        ("dispatched_at", f"{dt_type} NULL"),
        ("completed_at", f"{dt_type} NULL"),
    ]
    with target_engine.begin() as conn:
        for col_name, col_def in additions:
            if col_name not in existing:
                conn.execute(text(f"ALTER TABLE approval_actions ADD COLUMN {col_name} {col_def}"))


def _ensure_project_notify_column(target_engine) -> None:
    """Idempotent lightweight migration for projects.notify_enabled column."""
    inspector = inspect(target_engine)
    if not inspector.has_table("projects"):
        return
    existing = {col["name"] for col in inspector.get_columns("projects")}
    if "notify_enabled" in existing:
        return
    default_lit = "TRUE" if target_engine.dialect.name == "postgresql" else "1"
    with target_engine.begin() as conn:
        conn.execute(text(f"ALTER TABLE projects ADD COLUMN notify_enabled BOOLEAN NOT NULL DEFAULT {default_lit}"))


def init_db(target_engine=None) -> None:
    from . import models  # noqa: F401

    eng = target_engine or engine
    Base.metadata.create_all(bind=eng)
    _ensure_action_dispatch_columns(eng)
    _ensure_project_notify_column(eng)


def get_db() -> Generator[Session, None, None]:
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()
