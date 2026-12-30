from __future__ import annotations

from datetime import datetime
from typing import Any
from pydantic import BaseModel, ConfigDict, Field


class OrmModel(BaseModel):
    model_config = ConfigDict(from_attributes=True)


# --- Projects ---
class ProjectCreate(BaseModel):
    slug: str = Field(..., min_length=2, max_length=64, pattern=r"^[a-z0-9][a-z0-9-_]*$")
    name: str = Field(..., min_length=1, max_length=120)
    repo: str = Field(..., min_length=3, max_length=160)
    local_path: str = ""
    homepage_url: str = ""
    demo_url: str = ""
    phase: str = "seed-launch"
    autonomy_mode: str = "autonomous_first"
    facts_md: str = ""
    tracking_config: dict[str, Any] = Field(default_factory=dict)
    seed_default_channels: bool = True


class ProjectUpdate(BaseModel):
    name: str | None = None
    repo: str | None = None
    local_path: str | None = None
    homepage_url: str | None = None
    demo_url: str | None = None
    phase: str | None = None
    autonomy_mode: str | None = None
    facts_md: str | None = None
    tracking_config: dict[str, Any] | None = None
    is_active: bool | None = None
    notify_enabled: bool | None = None


class ProjectSummary(OrmModel):
    id: int
    slug: str
    name: str
    repo: str
    local_path: str
    homepage_url: str
    demo_url: str
    phase: str
    autonomy_mode: str
    is_active: bool
    notify_enabled: bool = True
    created_at: datetime
    updated_at: datetime
    latest_stars: int = 0
    latest_open_issues: int = 0
    latest_site_ok: bool | None = None
    pending_actions_count: int = 0
    ready_channels_count: int = 0
    open_feedback_count: int = 0
    active_posts_count: int = 0


class ProjectDetail(ProjectSummary):
    facts_md: str
    tracking_config: dict[str, Any] = Field(default_factory=dict)


# --- Tasks ---
class TaskCreate(BaseModel):
    code: str = Field(..., min_length=1, max_length=32)
    lane: str = Field(..., pattern=r"^(engineering|growth)$")
    tier: int = Field(default=1, ge=1, le=3)
    priority: int = Field(default=10, ge=1, le=999)
    title: str = Field(..., min_length=1, max_length=240)
    status: str = "pending"
    channel_key: str = ""
    branch: str = ""
    pr_url: str = ""
    artifact_path: str = ""
    rationale: str = ""


class TaskUpdate(BaseModel):
    title: str | None = None
    tier: int | None = None
    priority: int | None = None
    status: str | None = None
    channel_key: str | None = None
    branch: str | None = None
    pr_url: str | None = None
    artifact_path: str | None = None
    rationale: str | None = None
    selected_option: str | None = None


class TaskOut(OrmModel):
    id: int
    project_id: int
    code: str
    lane: str
    tier: int
    priority: int
    title: str
    status: str
    channel_key: str
    branch: str
    pr_url: str
    artifact_path: str
    rationale: str
    selected_option: str
    created_at: datetime
    updated_at: datetime


# --- Channels ---
class TaskRunIn(BaseModel):
    focus: str = ""


class ChannelCreate(BaseModel):
    channel_key: str = Field(..., min_length=1, max_length=64)
    label: str = Field(..., min_length=1, max_length=120)
    url: str = ""
    mode: str = "autonomous_browser_with_handoff"
    cooldown_days: int = Field(default=30, ge=1, le=365)
    status: str = "ready"
    notes: str = ""


class ChannelUpdate(BaseModel):
    label: str | None = None
    url: str | None = None
    mode: str | None = None
    cooldown_days: int | None = None
    status: str | None = None
    last_post_url: str | None = None
    notes: str | None = None


class ChannelDispatchIn(BaseModel):
    focus: str = ""


class ChannelPublishIn(BaseModel):
    post_url: str = Field(..., min_length=5, max_length=500)
    title: str = ""
    event_note: str = ""
    utm_url: str = ""
    track_days: int = Field(default=7, ge=1, le=90)


class ChannelOut(OrmModel):
    id: int
    project_id: int
    channel_key: str
    label: str
    url: str
    mode: str
    cooldown_days: int
    status: str
    last_posted_at: datetime | None
    last_post_url: str
    notes: str
    updated_at: datetime
    cooldown_remaining_days: int = 0
    is_eligible: bool = True


# --- Approval Actions ---
class CardButton(BaseModel):
    label: str
    choice: str
    type: str = "default"
    extra: dict[str, Any] = Field(default_factory=dict)


class ActionCreateIn(BaseModel):
    action_id: str | None = None
    kind: str = Field(..., pattern=r"^(approve_proposal|merge_pr|approve_growth|channel_handoff|submit_code|manual_run|generic)$")
    target_code: str = ""
    title: str = Field(..., min_length=1, max_length=240)
    summary: str = ""
    detail: str = ""
    reference_url: str = ""
    buttons: list[CardButton] = Field(default_factory=list)
    send_feishu_card: bool = True
    also_remind: bool = True


class ActionResolveIn(BaseModel):
    choice: str
    choice_label: str = ""
    resolved_via: str = "web_ui"
    extra: dict[str, Any] = Field(default_factory=dict)


class ActionClaimIn(BaseModel):
    runner_id: str = "local-runner"
    conversation_id: str = ""
    note: str = ""


class ActionCompleteIn(BaseModel):
    success: bool = True
    result: str = ""
    execution_url: str = ""
    conversation_id: str = ""
    notify: bool = True


class ActionRequeueIn(BaseModel):
    note: str = ""


class ActionOut(OrmModel):
    id: int
    action_id: str
    project_id: int
    project_slug: str = ""
    project_name: str = ""
    kind: str
    target_code: str
    title: str
    summary: str
    detail: str
    reference_url: str
    buttons: list[dict[str, Any]]
    feishu_message_id: str
    status: str
    choice: str
    choice_label: str
    resolved_via: str
    dispatch_status: str = "none"
    dispatch_runner: str = ""
    dispatch_conversation_id: str = ""
    execution_result: str = ""
    execution_url: str = ""
    created_at: datetime
    resolved_at: datetime | None
    dispatched_at: datetime | None = None
    completed_at: datetime | None = None


# --- Metrics & Feedback ---
class MetricCreateIn(BaseModel):
    stars: int = 0
    forks: int = 0
    open_issues: int = 0
    open_prs: int = 0
    license_spdx: str = ""
    site_ok: bool = True
    site_latency_ms: int = 0
    event_note: str = ""
    extra_metrics: dict[str, Any] = Field(default_factory=dict)


class MetricOut(OrmModel):
    id: int
    project_id: int
    recorded_at: datetime
    stars: int
    forks: int
    open_issues: int
    open_prs: int
    license_spdx: str
    site_ok: bool
    site_latency_ms: int
    event_note: str
    extra_metrics: dict[str, Any] = Field(default_factory=dict)


class FeedbackCreateIn(BaseModel):
    category: str = Field(default="feature_request", pattern=r"^(bug|conversion_blocker|feature_request|testimonial)$")
    source: str = "manual"
    content: str = Field(..., min_length=1)
    source_url: str = ""


class FeedbackUpdateIn(BaseModel):
    status: str | None = Field(default=None, pattern=r"^(open|triaged|resolved|ignored)$")
    category: str | None = Field(default=None, pattern=r"^(bug|conversion_blocker|feature_request|testimonial)$")
    content: str | None = None
    source_url: str | None = None
    linked_task_code: str | None = None


class FeedbackPromoteIn(BaseModel):
    lane: str = Field(default="engineering", pattern=r"^(engineering|growth)$")
    code: str = ""
    title: str = ""
    tier: int = Field(default=1, ge=1, le=3)
    priority: int = Field(default=5, ge=1, le=999)
    dispatch_now: bool = False


class FeedbackOut(OrmModel):
    id: int
    project_id: int
    category: str
    source: str
    content: str
    source_url: str
    status: str
    linked_task_code: str = ""
    created_at: datetime
    updated_at: datetime | None = None


# --- Published Posts & Content Tracking ---
class PostCreateIn(BaseModel):
    channel_key: str = Field(..., min_length=1, max_length=64)
    title: str = ""
    post_url: str = Field(..., min_length=5, max_length=500)
    utm_url: str = ""
    published_at: datetime | None = None
    track_days: int = Field(default=7, ge=1, le=90)
    notes: str = ""
    update_channel: bool = True


class PostUpdateIn(BaseModel):
    title: str | None = None
    post_url: str | None = None
    utm_url: str | None = None
    tracking_status: str | None = Field(default=None, pattern=r"^(active|paused|archived|deleted)$")
    tracking_until: datetime | None = None
    notes: str | None = None


class PostSnapshotCreateIn(BaseModel):
    is_alive: bool = True
    views: int = Field(default=0, ge=0)
    likes: int = Field(default=0, ge=0)
    bookmarks: int = Field(default=0, ge=0)
    comments: int = Field(default=0, ge=0)
    shares: int = Field(default=0, ge=0)
    clicks: int = Field(default=0, ge=0)
    extra_data: dict[str, Any] = Field(default_factory=dict)
    new_comments: list[str] = Field(default_factory=list)
    sync_comments_to_feedback: bool = False


class PostSnapshotOut(OrmModel):
    id: int
    post_id: int
    recorded_at: datetime
    is_alive: bool
    views: int
    likes: int
    bookmarks: int
    comments: int
    shares: int
    clicks: int
    extra_data: dict[str, Any] = Field(default_factory=dict)


class PostOut(OrmModel):
    id: int
    project_id: int
    channel_key: str
    channel_label: str = ""
    title: str
    post_url: str
    utm_url: str
    published_at: datetime
    tracking_status: str
    tracking_until: datetime | None = None
    last_checked_at: datetime | None = None
    is_alive: bool
    latest_views: int
    latest_likes: int
    latest_bookmarks: int
    latest_comments: int
    latest_shares: int
    latest_clicks: int
    baseline_stars: int
    star_delta_7d: int
    notes: str
    last_error: str
    created_at: datetime
    updated_at: datetime
    age_hours: int = 0
    remaining_track_days: int = 0
    snapshots_count: int = 0
    supports_auto_collect: bool = False


class OpsImportIn(BaseModel):
    ops_dir: str = r"C:\codespace\bbtalk-ops"
    slug: str = "bbtalk"


# --- Notification Settings ---
class NotificationSettingsOut(BaseModel):
    feishu_enabled: bool = True
    bark_enabled: bool = True
    dingtalk_enabled: bool = True
    notify_on_action_created: bool = True
    notify_on_action_completed: bool = True
    feishu_configured: bool = False
    bark_configured: bool = False
    dingtalk_configured: bool = False
    updated_at: datetime | None = None


class NotificationSettingsUpdate(BaseModel):
    feishu_enabled: bool | None = None
    bark_enabled: bool | None = None
    dingtalk_enabled: bool | None = None
    notify_on_action_created: bool | None = None
    notify_on_action_completed: bool | None = None


class NotificationTestIn(BaseModel):
    channel: str = Field(default="all", pattern=r"^(feishu|bark|dingtalk|all)$")
    message: str = ""


class ManualTriggerIn(BaseModel):
    mode: str = Field(..., pattern=r"^(blitz|pulse|build|review|optimize_loop)$")
    focus: str = ""
    title: str = ""
