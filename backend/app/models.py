from __future__ import annotations

from datetime import datetime, timezone
from sqlalchemy import JSON, Boolean, DateTime, Float, ForeignKey, Integer, String, Text, UniqueConstraint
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
    north_star_metric: Mapped[str] = mapped_column(String(48), default="registered_users", nullable=False)
    tracking_config: Mapped[dict] = mapped_column(JSON, default=dict, nullable=False)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    notify_enabled: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, onupdate=utcnow, nullable=False)

    tasks: Mapped[list["TaskItem"]] = relationship(back_populates="project", cascade="all, delete-orphan")
    channels: Mapped[list["ChannelState"]] = relationship(back_populates="project", cascade="all, delete-orphan")
    actions: Mapped[list["ApprovalAction"]] = relationship(back_populates="project", cascade="all, delete-orphan")
    metrics: Mapped[list["MetricSnapshot"]] = relationship(back_populates="project", cascade="all, delete-orphan")
    feedbacks: Mapped[list["FeedbackEntry"]] = relationship(back_populates="project", cascade="all, delete-orphan")
    posts: Mapped[list["PublishedPost"]] = relationship(back_populates="project", cascade="all, delete-orphan")
    experiments: Mapped[list["GrowthExperiment"]] = relationship(back_populates="project", cascade="all, delete-orphan")
    memories: Mapped[list["StrategyMemory"]] = relationship(back_populates="project", cascade="all, delete-orphan")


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
    registered_users: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    new_users_24h: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    new_users_7d: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    dau: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    wau: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    activated_users: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    paid_users: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    core_actions_7d: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    event_note: Mapped[str] = mapped_column(String(200), default="", nullable=False)
    extra_metrics: Mapped[dict] = mapped_column(JSON, default=dict, nullable=False)

    project: Mapped["Project"] = relationship(back_populates="metrics")


class FeedbackEntry(Base):
    __tablename__ = "feedback_entries"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    project_id: Mapped[int] = mapped_column(ForeignKey("projects.id", ondelete="CASCADE"), index=True, nullable=False)
    category: Mapped[str] = mapped_column(String(32), default="feature_request", nullable=False)
    source: Mapped[str] = mapped_column(String(80), default="manual", nullable=False)
    content: Mapped[str] = mapped_column(Text, nullable=False)
    source_url: Mapped[str] = mapped_column(String(300), default="", nullable=False)
    status: Mapped[str] = mapped_column(String(24), default="open", nullable=False)  # open | triaged | resolved | ignored
    linked_task_code: Mapped[str] = mapped_column(String(32), default="", nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, onupdate=utcnow, nullable=False)

    project: Mapped["Project"] = relationship(back_populates="feedbacks")


class PublishedPost(Base):
    __tablename__ = "published_posts"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    project_id: Mapped[int] = mapped_column(ForeignKey("projects.id", ondelete="CASCADE"), index=True, nullable=False)
    channel_key: Mapped[str] = mapped_column(String(64), index=True, nullable=False)
    title: Mapped[str] = mapped_column(String(240), default="", nullable=False)
    post_url: Mapped[str] = mapped_column(String(500), nullable=False)
    utm_url: Mapped[str] = mapped_column(String(500), default="", nullable=False)
    published_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, index=True, nullable=False)
    tracking_status: Mapped[str] = mapped_column(
        String(24), default="active", nullable=False
    )  # active | paused | archived | deleted
    tracking_until: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    last_checked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    is_alive: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    latest_views: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    latest_likes: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    latest_bookmarks: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    latest_comments: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    latest_shares: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    latest_clicks: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    baseline_stars: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    star_delta_7d: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    notes: Mapped[str] = mapped_column(Text, default="", nullable=False)
    last_error: Mapped[str] = mapped_column(Text, default="", nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, onupdate=utcnow, nullable=False)

    project: Mapped["Project"] = relationship(back_populates="posts")
    snapshots: Mapped[list["PostMetricSnapshot"]] = relationship(back_populates="post", cascade="all, delete-orphan")


class PostMetricSnapshot(Base):
    __tablename__ = "post_metric_snapshots"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    post_id: Mapped[int] = mapped_column(ForeignKey("published_posts.id", ondelete="CASCADE"), index=True, nullable=False)
    recorded_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, index=True, nullable=False)
    is_alive: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    views: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    likes: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    bookmarks: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    comments: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    shares: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    clicks: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    extra_data: Mapped[dict] = mapped_column(JSON, default=dict, nullable=False)

    post: Mapped["PublishedPost"] = relationship(back_populates="snapshots")


class GrowthExperiment(Base):
    __tablename__ = "growth_experiments"
    __table_args__ = (UniqueConstraint("project_id", "code", name="uq_experiment_project_code"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    project_id: Mapped[int] = mapped_column(ForeignKey("projects.id", ondelete="CASCADE"), index=True, nullable=False)
    code: Mapped[str] = mapped_column(String(32), nullable=False)  # EXP-1, EXP-2
    title: Mapped[str] = mapped_column(String(240), nullable=False)
    agent_role: Mapped[str] = mapped_column(
        String(32), default="content", nullable=False
    )  # analyst | strategist | content | cro | community
    strategy_tag: Mapped[str] = mapped_column(String(64), default="general", nullable=False)
    hypothesis: Mapped[str] = mapped_column(Text, nullable=False)
    execution_plan: Mapped[str] = mapped_column(Text, default="", nullable=False)
    target_metric: Mapped[str] = mapped_column(String(48), default="registered_users", nullable=False)
    baseline_value: Mapped[float] = mapped_column(Float, default=0.0, nullable=False)
    target_value: Mapped[float] = mapped_column(Float, default=0.0, nullable=False)
    actual_value: Mapped[float | None] = mapped_column(Float, nullable=True)
    observation_days: Mapped[int] = mapped_column(Integer, default=7, nullable=False)
    status: Mapped[str] = mapped_column(
        String(24), default="proposed", nullable=False
    )  # proposed | running | evaluating | won | lost | mutated | cancelled
    verdict_summary: Mapped[str] = mapped_column(Text, default="", nullable=False)
    next_mutation: Mapped[str] = mapped_column(Text, default="", nullable=False)
    parent_experiment_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    linked_task_code: Mapped[str] = mapped_column(String(32), default="", nullable=False)
    linked_post_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    evaluate_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, onupdate=utcnow, nullable=False)

    project: Mapped["Project"] = relationship(back_populates="experiments")


class StrategyMemory(Base):
    __tablename__ = "strategy_memories"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    project_id: Mapped[int] = mapped_column(ForeignKey("projects.id", ondelete="CASCADE"), index=True, nullable=False)
    memory_type: Mapped[str] = mapped_column(
        String(32), default="winning_playbook", nullable=False
    )  # winning_playbook | anti_pattern | insight
    agent_role: Mapped[str] = mapped_column(String(32), default="strategist", nullable=False)
    strategy_tag: Mapped[str] = mapped_column(String(64), default="general", nullable=False)
    title: Mapped[str] = mapped_column(String(200), nullable=False)
    content: Mapped[str] = mapped_column(Text, nullable=False)
    evidence: Mapped[str] = mapped_column(Text, default="", nullable=False)
    confidence: Mapped[int] = mapped_column(Integer, default=3, nullable=False)  # 1..5
    source_experiment_code: Mapped[str] = mapped_column(String(32), default="", nullable=False)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, onupdate=utcnow, nullable=False)

    project: Mapped["Project"] = relationship(back_populates="memories")


class NotificationSetting(Base):
    __tablename__ = "notification_settings"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, default=1)
    feishu_enabled: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    bark_enabled: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    dingtalk_enabled: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    notify_on_action_created: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    notify_on_action_completed: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, onupdate=utcnow, nullable=False)
