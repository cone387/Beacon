from __future__ import annotations

from datetime import datetime, timezone
from sqlalchemy import JSON, Boolean, DateTime, ForeignKey, Integer, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column, relationship

from .database import Base


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


class Project(Base):
    __tablename__ = "projects"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    slug: Mapped[str] = mapped_column(String(64), unique=True, index=True, nullable=False)
    name: Mapped[str] = mapped_column(String(120), nullable=False)
    repo: Mapped[str] = mapped_column(String(160), nullable=False)
    local_path: Mapped[str] = mapped_column(String(500), default="", nullable=False)
    homepage_url: Mapped[str] = mapped_column(String(300), default="", nullable=False)
    demo_url: Mapped[str] = mapped_column(String(300), default="", nullable=False)
    phase: Mapped[str] = mapped_column(String(80), default="seed-launch", nullable=False)
    autonomy_mode: Mapped[str] = mapped_column(String(40), default="autonomous_first", nullable=False)
    facts_md: Mapped[str] = mapped_column(Text, default="", nullable=False)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    notify_enabled: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, onupdate=utcnow, nullable=False)

    tasks: Mapped[list["TaskItem"]] = relationship(back_populates="project", cascade="all, delete-orphan")
    channels: Mapped[list["ChannelState"]] = relationship(back_populates="project", cascade="all, delete-orphan")
    actions: Mapped[list["ApprovalAction"]] = relationship(back_populates="project", cascade="all, delete-orphan")
    metrics: Mapped[list["MetricSnapshot"]] = relationship(back_populates="project", cascade="all, delete-orphan")
    feedbacks: Mapped[list["FeedbackEntry"]] = relationship(back_populates="project", cascade="all, delete-orphan")


class TaskItem(Base):
    __tablename__ = "tasks"
    __table_args__ = (UniqueConstraint("project_id", "code", name="uq_task_project_code"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    project_id: Mapped[int] = mapped_column(ForeignKey("projects.id", ondelete="CASCADE"), index=True, nullable=False)
    code: Mapped[str] = mapped_column(String(32), nullable=False)  # E1, E2, G1, etc.
    lane: Mapped[str] = mapped_column(String(24), nullable=False)  # engineering | growth
    tier: Mapped[int] = mapped_column(Integer, default=1, nullable=False)  # 1=auto PR/draft, 2=proposal approval
    priority: Mapped[int] = mapped_column(Integer, default=10, nullable=False)
    title: Mapped[str] = mapped_column(String(240), nullable=False)
    status: Mapped[str] = mapped_column(String(32), default="pending", nullable=False)
    channel_key: Mapped[str] = mapped_column(String(64), default="", nullable=False)
    branch: Mapped[str] = mapped_column(String(160), default="", nullable=False)
    pr_url: Mapped[str] = mapped_column(String(300), default="", nullable=False)
    artifact_path: Mapped[str] = mapped_column(String(500), default="", nullable=False)
    rationale: Mapped[str] = mapped_column(Text, default="", nullable=False)
    selected_option: Mapped[str] = mapped_column(String(64), default="", nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, onupdate=utcnow, nullable=False)

    project: Mapped["Project"] = relationship(back_populates="tasks")


class ChannelState(Base):
    __tablename__ = "channels"
    __table_args__ = (UniqueConstraint("project_id", "channel_key", name="uq_channel_project_key"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    project_id: Mapped[int] = mapped_column(ForeignKey("projects.id", ondelete="CASCADE"), index=True, nullable=False)
    channel_key: Mapped[str] = mapped_column(String(64), nullable=False)
    label: Mapped[str] = mapped_column(String(120), nullable=False)
    url: Mapped[str] = mapped_column(String(300), default="", nullable=False)
    mode: Mapped[str] = mapped_column(String(48), default="autonomous_browser_with_handoff", nullable=False)
    cooldown_days: Mapped[int] = mapped_column(Integer, default=30, nullable=False)
    status: Mapped[str] = mapped_column(String(32), default="ready", nullable=False)
    last_posted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    last_post_url: Mapped[str] = mapped_column(String(300), default="", nullable=False)
    notes: Mapped[str] = mapped_column(Text, default="", nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, onupdate=utcnow, nullable=False)

    project: Mapped["Project"] = relationship(back_populates="channels")


class ApprovalAction(Base):
    __tablename__ = "approval_actions"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    action_id: Mapped[str] = mapped_column(String(80), unique=True, index=True, nullable=False)
    project_id: Mapped[int] = mapped_column(ForeignKey("projects.id", ondelete="CASCADE"), index=True, nullable=False)
    kind: Mapped[str] = mapped_column(String(40), nullable=False)  # approve_proposal | merge_pr | approve_growth | submit_code
    target_code: Mapped[str] = mapped_column(String(64), default="", nullable=False)
    title: Mapped[str] = mapped_column(String(240), nullable=False)
    summary: Mapped[str] = mapped_column(Text, default="", nullable=False)
    detail: Mapped[str] = mapped_column(Text, default="", nullable=False)
    reference_url: Mapped[str] = mapped_column(String(300), default="", nullable=False)
    buttons: Mapped[list] = mapped_column(JSON, default=list, nullable=False)
    feishu_message_id: Mapped[str] = mapped_column(String(120), default="", nullable=False)
    status: Mapped[str] = mapped_column(String(24), default="pending", nullable=False)  # pending | resolved
    choice: Mapped[str] = mapped_column(String(64), default="", nullable=False)
    choice_label: Mapped[str] = mapped_column(String(160), default="", nullable=False)
    resolved_via: Mapped[str] = mapped_column(String(32), default="", nullable=False)  # feishu_card | web_ui | api
    dispatch_status: Mapped[str] = mapped_column(
        String(24), default="none", nullable=False
    )  # none | queued | running | done | failed
    dispatch_runner: Mapped[str] = mapped_column(String(120), default="", nullable=False)
    dispatch_conversation_id: Mapped[str] = mapped_column(String(120), default="", nullable=False)
    execution_result: Mapped[str] = mapped_column(Text, default="", nullable=False)
    execution_url: Mapped[str] = mapped_column(String(300), default="", nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)
    resolved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    dispatched_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    project: Mapped["Project"] = relationship(back_populates="actions")


class MetricSnapshot(Base):
    __tablename__ = "metric_snapshots"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    project_id: Mapped[int] = mapped_column(ForeignKey("projects.id", ondelete="CASCADE"), index=True, nullable=False)
    recorded_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, index=True, nullable=False)
    stars: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    forks: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    open_issues: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    open_prs: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    license_spdx: Mapped[str] = mapped_column(String(32), default="", nullable=False)
    site_ok: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    site_latency_ms: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    event_note: Mapped[str] = mapped_column(String(200), default="", nullable=False)

    project: Mapped["Project"] = relationship(back_populates="metrics")


class FeedbackEntry(Base):
    __tablename__ = "feedback_entries"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    project_id: Mapped[int] = mapped_column(ForeignKey("projects.id", ondelete="CASCADE"), index=True, nullable=False)
    category: Mapped[str] = mapped_column(String(32), default="feature_request", nullable=False)
    source: Mapped[str] = mapped_column(String(80), default="manual", nullable=False)
    content: Mapped[str] = mapped_column(Text, nullable=False)
    source_url: Mapped[str] = mapped_column(String(300), default="", nullable=False)
    status: Mapped[str] = mapped_column(String(24), default="open", nullable=False)  # open | triaged | resolved
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)

    project: Mapped["Project"] = relationship(back_populates="feedbacks")


class NotificationSetting(Base):
    __tablename__ = "notification_settings"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, default=1)
    feishu_enabled: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    bark_enabled: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    dingtalk_enabled: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    notify_on_action_created: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    notify_on_action_completed: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, onupdate=utcnow, nullable=False)
