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
    return create_engine(db_url, connect_args=connect_args, pool_pre_ping=True, future=True)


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


def _ensure_project_columns(target_engine) -> None:
    """Idempotent lightweight migration for projects columns."""
    inspector = inspect(target_engine)
    if not inspector.has_table("projects"):
        return
    existing = {col["name"] for col in inspector.get_columns("projects")}
    is_pg = target_engine.dialect.name == "postgresql"
    default_bool = "TRUE" if is_pg else "1"
    json_type = "JSON" if is_pg else "TEXT"
    additions: list[tuple[str, str]] = [
        ("notify_enabled", f"BOOLEAN NOT NULL DEFAULT {default_bool}"),
        ("north_star_metric", "VARCHAR(48) NOT NULL DEFAULT 'registered_users'"),
        ("tracking_config", f"{json_type} NOT NULL DEFAULT '{{}}'"),
    ]
    with target_engine.begin() as conn:
        for col_name, col_def in additions:
            if col_name not in existing:
                conn.execute(text(f"ALTER TABLE projects ADD COLUMN {col_name} {col_def}"))


def _ensure_metric_and_feedback_columns(target_engine) -> None:
    """Idempotent lightweight migration for metric_snapshots & feedback_entries."""
    inspector = inspect(target_engine)
    is_pg = target_engine.dialect.name == "postgresql"
    json_type = "JSON" if is_pg else "TEXT"
    dt_type = "TIMESTAMPTZ" if is_pg else "DATETIME"
    now_expr = "NOW()" if is_pg else "CURRENT_TIMESTAMP"

    with target_engine.begin() as conn:
        if inspector.has_table("metric_snapshots"):
            existing_m = {col["name"] for col in inspector.get_columns("metric_snapshots")}
            metric_additions: list[tuple[str, str]] = [
                ("registered_users", "INTEGER NOT NULL DEFAULT 0"),
                ("new_users_24h", "INTEGER NOT NULL DEFAULT 0"),
                ("new_users_7d", "INTEGER NOT NULL DEFAULT 0"),
                ("dau", "INTEGER NOT NULL DEFAULT 0"),
                ("wau", "INTEGER NOT NULL DEFAULT 0"),
                ("activated_users", "INTEGER NOT NULL DEFAULT 0"),
                ("paid_users", "INTEGER NOT NULL DEFAULT 0"),
                ("core_actions_7d", "INTEGER NOT NULL DEFAULT 0"),
                ("extra_metrics", f"{json_type} NOT NULL DEFAULT '{{}}'"),
            ]
            for col_name, col_def in metric_additions:
                if col_name not in existing_m:
                    conn.execute(text(f"ALTER TABLE metric_snapshots ADD COLUMN {col_name} {col_def}"))

        if inspector.has_table("feedback_entries"):
            existing_f = {col["name"] for col in inspector.get_columns("feedback_entries")}
            if "linked_task_code" not in existing_f:
                conn.execute(text("ALTER TABLE feedback_entries ADD COLUMN linked_task_code VARCHAR(32) NOT NULL DEFAULT ''"))
            if "updated_at" not in existing_f:
                if is_pg:
                    conn.execute(text(f"ALTER TABLE feedback_entries ADD COLUMN updated_at {dt_type} NOT NULL DEFAULT {now_expr}"))
                else:
                    conn.execute(text("ALTER TABLE feedback_entries ADD COLUMN updated_at DATETIME NULL"))
                    conn.execute(
                        text(
                            "UPDATE feedback_entries SET updated_at = COALESCE(created_at, CURRENT_TIMESTAMP) "
                            "WHERE updated_at IS NULL"
                        )
                    )


def init_db(target_engine=None) -> None:
    from . import models  # noqa: F401

    eng = target_engine or engine
    Base.metadata.create_all(bind=eng)
    _ensure_action_dispatch_columns(eng)
    _ensure_project_columns(eng)
    _ensure_metric_and_feedback_columns(eng)


def get_db() -> Generator[Session, None, None]:
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()
