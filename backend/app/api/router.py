from __future__ import annotations

import json
import re
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import desc, select
from sqlalchemy.orm import Session

from ..database import get_db
from .auth import require_auth
from ..models import (
    ApprovalAction,
    ChannelState,
    FeedbackEntry,
    MetricSnapshot,
    PostMetricSnapshot,
    Project,
    PublishedPost,
    TaskItem,
)
from ..schemas import (
    ActionClaimIn,
    ActionCompleteIn,
    ActionCreateIn,
    ActionOut,
    ActionRequeueIn,
    ActionResolveIn,
    ChannelCreate,
    ChannelDispatchIn,
    ChannelOut,
    ChannelPublishIn,
    ChannelUpdate,
    FeedbackCreateIn,
    FeedbackOut,
    FeedbackPromoteIn,
    FeedbackUpdateIn,
    ManualTriggerIn,
    MetricCreateIn,
    MetricOut,
    NotificationSettingsOut,
    NotificationSettingsUpdate,
    NotificationTestIn,
    OpsImportIn,
    PostCreateIn,
    PostOut,
    PostSnapshotCreateIn,
    PostSnapshotOut,
    PostUpdateIn,
    ProjectCreate,
    ProjectDetail,
    ProjectSummary,
    ProjectUpdate,
    TaskCreate,
    TaskOut,
    TaskRunIn,
    TaskUpdate,
)
from ..services.action_executor import resolve_action_in_db
from ..services.collector import collect_project_metrics, sync_project_prs_in_db
from ..services.feishu_bridge import feishu_bridge
from ..services.notifier import (
    get_channel_readiness,
    get_or_create_notification_settings,
    send_feishu_card,
    send_feishu_text,
    send_reminders,
)
from ..services.post_collector import (
    build_utm_url,
    collect_post_metrics_from_web,
    record_post_snapshot_in_db,
    supports_auto_collect,
)
from ..services.scheduler import beacon_scheduler

router = APIRouter(prefix="/api/v1", dependencies=[Depends(require_auth)])
public_router = APIRouter(prefix="/api/v1")

DEFAULT_CHANNELS: list[dict[str, Any]] = [
    {"channel_key": "v2ex", "label": "V2EX (/go/share)", "url": "https://www.v2ex.com/go/share", "cooldown_days": 30, "mode": "autonomous_browser_with_handoff"},
    {"channel_key": "linux_do", "label": "Linux.do (开源分享)", "url": "https://linux.do", "cooldown_days": 21, "mode": "autonomous_browser_with_handoff"},
    {"channel_key": "ruanyf_weekly", "label": "阮一峰科技爱好者周刊", "url": "https://github.com/ruanyf/weekly/issues", "cooldown_days": 90, "mode": "autonomous_github_api"},
    {"channel_key": "xiaohongshu", "label": "小红书", "url": "https://creator.xiaohongshu.com", "cooldown_days": 3, "mode": "autonomous_browser_with_handoff"},
    {"channel_key": "juejin", "label": "掘金 (工程实践)", "url": "https://juejin.cn", "cooldown_days": 14, "mode": "autonomous_browser_with_handoff"},
    {"channel_key": "reddit_selfhosted", "label": "Reddit r/selfhosted", "url": "https://www.reddit.com/r/selfhosted", "cooldown_days": 30, "mode": "autonomous_browser_with_handoff"},
    {"channel_key": "product_hunt", "label": "Product Hunt", "url": "https://www.producthunt.com", "cooldown_days": 180, "mode": "autonomous_browser_with_handoff"},
]


def _ensure_utc(dt: datetime | None) -> datetime | None:
    if dt is None:
        return None
    return dt if dt.tzinfo is not None else dt.replace(tzinfo=timezone.utc)


def _channel_to_out(ch: ChannelState) -> ChannelOut:
    now = datetime.now(timezone.utc)
    remaining = 0
    last_dt = _ensure_utc(ch.last_posted_at)
    if last_dt is not None:
        unlock_at = last_dt + timedelta(days=ch.cooldown_days)
        if unlock_at > now:
            remaining = max(1, int((unlock_at - now).total_seconds() // 86400) + 1)
    eligible = ch.status == "ready" and remaining == 0
    return ChannelOut(
        id=ch.id,
        project_id=ch.project_id,
        channel_key=ch.channel_key,
        label=ch.label,
        url=ch.url,
        mode=ch.mode,
        cooldown_days=ch.cooldown_days,
        status=ch.status,
        last_posted_at=ch.last_posted_at,
        last_post_url=ch.last_post_url,
        notes=ch.notes,
        updated_at=ch.updated_at,
        cooldown_remaining_days=remaining,
        is_eligible=eligible,
    )


def _project_to_summary(db: Session, p: Project, include_facts: bool = False) -> ProjectSummary | ProjectDetail:
    latest_metric = db.scalar(
        select(MetricSnapshot)
        .where(MetricSnapshot.project_id == p.id)
        .order_by(desc(MetricSnapshot.recorded_at))
        .limit(1)
    )
    pending_actions = db.scalars(
        select(ApprovalAction).where(ApprovalAction.project_id == p.id, ApprovalAction.status == "pending")
    ).all()
    channels = db.scalars(select(ChannelState).where(ChannelState.project_id == p.id)).all()
    ready_count = sum(1 for c in channels if _channel_to_out(c).is_eligible)
    open_feedback_count = len(
        db.scalars(
            select(FeedbackEntry.id).where(FeedbackEntry.project_id == p.id, FeedbackEntry.status == "open")
        ).all()
    )
    active_posts_count = len(
        db.scalars(
            select(PublishedPost.id).where(
                PublishedPost.project_id == p.id,
                PublishedPost.tracking_status == "active",
            )
        ).all()
    )

    base = dict(
        id=p.id,
        slug=p.slug,
        name=p.name,
        repo=p.repo,
        local_path=p.local_path,
        homepage_url=p.homepage_url,
        demo_url=p.demo_url,
        phase=p.phase,
        autonomy_mode=p.autonomy_mode,
        is_active=p.is_active,
        notify_enabled=p.notify_enabled,
        created_at=p.created_at,
        updated_at=p.updated_at,
        latest_stars=latest_metric.stars if latest_metric else 0,
        latest_open_issues=latest_metric.open_issues if latest_metric else 0,
        latest_site_ok=latest_metric.site_ok if latest_metric else None,
        pending_actions_count=len(pending_actions),
        ready_channels_count=ready_count,
        open_feedback_count=open_feedback_count,
        active_posts_count=active_posts_count,
    )
    if include_facts:
        return ProjectDetail(**base, facts_md=p.facts_md, tracking_config=p.tracking_config or {})
    return ProjectSummary(**base)


def _get_project_or_404(db: Session, slug: str) -> Project:
    proj = db.scalar(select(Project).where(Project.slug == slug))
    if proj is None:
        raise HTTPException(status_code=404, detail=f"Project '{slug}' not found")
    return proj


def _action_to_out(db: Session, a: ApprovalAction) -> ActionOut:
    proj = db.get(Project, a.project_id)
    return ActionOut(
        id=a.id,
        action_id=a.action_id,
        project_id=a.project_id,
        project_slug=proj.slug if proj else "",
        project_name=proj.name if proj else "",
        kind=a.kind,
        target_code=a.target_code,
        title=a.title,
        summary=a.summary,
        detail=a.detail,
        reference_url=a.reference_url,
        buttons=a.buttons or [],
        feishu_message_id=a.feishu_message_id,
        status=a.status,
        choice=a.choice,
        choice_label=a.choice_label,
        resolved_via=a.resolved_via,
        dispatch_status=a.dispatch_status,
        dispatch_runner=a.dispatch_runner,
        dispatch_conversation_id=a.dispatch_conversation_id,
        execution_result=a.execution_result,
        execution_url=a.execution_url,
        created_at=a.created_at,
        resolved_at=a.resolved_at,
        dispatched_at=a.dispatched_at,
        completed_at=a.completed_at,
    )


def _post_to_out(db: Session, post: PublishedPost, channel_labels: dict[str, str] | None = None) -> PostOut:
    now = datetime.now(timezone.utc)
    pub = _ensure_utc(post.published_at) or now
    until = _ensure_utc(post.tracking_until)
    age_hours = max(0, int((now - pub).total_seconds() // 3600))
    remaining_days = 0
    if until is not None and until > now and post.tracking_status == "active":
        remaining_days = max(1, int((until - now).total_seconds() // 86400) + 1)

    label = ""
    if channel_labels is not None:
        label = channel_labels.get(post.channel_key, post.channel_key)
    else:
        ch = db.scalar(
            select(ChannelState).where(
                ChannelState.project_id == post.project_id,
                ChannelState.channel_key == post.channel_key,
            )
        )
        label = ch.label if ch else post.channel_key

    snaps_count = len(db.scalars(select(PostMetricSnapshot.id).where(PostMetricSnapshot.post_id == post.id)).all())

    return PostOut(
        id=post.id,
        project_id=post.project_id,
        channel_key=post.channel_key,
        channel_label=label,
        title=post.title,
        post_url=post.post_url,
        utm_url=post.utm_url,
        published_at=post.published_at,
        tracking_status=post.tracking_status,
        tracking_until=post.tracking_until,
        last_checked_at=post.last_checked_at,
        is_alive=post.is_alive,
        latest_views=post.latest_views,
        latest_likes=post.latest_likes,
        latest_bookmarks=post.latest_bookmarks,
        latest_comments=post.latest_comments,
        latest_shares=post.latest_shares,
        latest_clicks=post.latest_clicks,
        baseline_stars=post.baseline_stars,
        star_delta_7d=post.star_delta_7d,
        notes=post.notes,
        last_error=post.last_error,
        created_at=post.created_at,
        updated_at=post.updated_at,
        age_hours=age_hours,
        remaining_track_days=remaining_days,
        snapshots_count=snaps_count,
        supports_auto_collect=supports_auto_collect(post.post_url),
    )


def _next_task_code(db: Session, project_id: int, lane: str) -> str:
    prefix = "E" if lane == "engineering" else "G"
    existing = db.scalars(select(TaskItem.code).where(TaskItem.project_id == project_id)).all()
    max_num = 0
    for code in existing:
        m = re.match(rf"^{prefix}(\d+)$", code.strip(), re.IGNORECASE)
        if m:
            max_num = max(max_num, int(m.group(1)))
    return f"{prefix}{max_num + 1}"


# --- Health ---
@public_router.get("/health")
def health(db: Session = Depends(get_db)) -> dict[str, Any]:
    projects_count = len(db.scalars(select(Project.id)).all())
    pending_count = len(db.scalars(select(ApprovalAction.id).where(ApprovalAction.status == "pending")).all())
    return {
        "ok": True,
        "projects_count": projects_count,
        "pending_actions_count": pending_count,
        "feishu_bridge": {
            "running": feishu_bridge.running,
            "connected": bool(feishu_bridge.running and feishu_bridge.connected_app_id),
            "last_error": feishu_bridge.last_error,
        },
        "scheduler": beacon_scheduler.status_dict(),
    }


# --- Projects ---
@router.get("/projects", response_model=list[ProjectSummary])
def list_projects(db: Session = Depends(get_db)):
    projects = db.scalars(select(Project).order_by(Project.created_at.asc())).all()
    return [_project_to_summary(db, p) for p in projects]


@router.post("/projects", response_model=ProjectDetail, status_code=201)
def create_project(payload: ProjectCreate, db: Session = Depends(get_db)):
    if db.scalar(select(Project).where(Project.slug == payload.slug)):
        raise HTTPException(status_code=409, detail=f"Project slug '{payload.slug}' already exists")
    proj = Project(
        slug=payload.slug,
        name=payload.name,
        repo=payload.repo,
        local_path=payload.local_path,
        homepage_url=payload.homepage_url,
        demo_url=payload.demo_url,
        phase=payload.phase,
        autonomy_mode=payload.autonomy_mode,
        facts_md=payload.facts_md,
        tracking_config=payload.tracking_config,
    )
    db.add(proj)
    db.flush()

    if payload.seed_default_channels:
        for ch in DEFAULT_CHANNELS:
            db.add(ChannelState(project_id=proj.id, **ch))

    db.commit()
    db.refresh(proj)
    return _project_to_summary(db, proj, include_facts=True)


@router.get("/projects/{slug}", response_model=ProjectDetail)
def get_project(slug: str, db: Session = Depends(get_db)):
    proj = _get_project_or_404(db, slug)
    return _project_to_summary(db, proj, include_facts=True)


@router.patch("/projects/{slug}", response_model=ProjectDetail)
def update_project(slug: str, payload: ProjectUpdate, db: Session = Depends(get_db)):
    proj = _get_project_or_404(db, slug)
    for field, value in payload.model_dump(exclude_unset=True).items():
        setattr(proj, field, value)
    db.commit()
    db.refresh(proj)
    return _project_to_summary(db, proj, include_facts=True)


@router.delete("/projects/{slug}", status_code=204)
def delete_project(slug: str, db: Session = Depends(get_db)):
    proj = _get_project_or_404(db, slug)
    db.delete(proj)
    db.commit()


# --- Tasks ---
@router.get("/projects/{slug}/tasks", response_model=list[TaskOut])
def list_tasks(slug: str, lane: str | None = None, db: Session = Depends(get_db)):
    proj = _get_project_or_404(db, slug)
    stmt = select(TaskItem).where(TaskItem.project_id == proj.id)
    if lane:
        stmt = stmt.where(TaskItem.lane == lane)
    stmt = stmt.order_by(TaskItem.priority.asc(), TaskItem.created_at.asc())
    return db.scalars(stmt).all()


@router.post("/projects/{slug}/tasks", response_model=TaskOut, status_code=201)
def create_task(slug: str, payload: TaskCreate, db: Session = Depends(get_db)):
    proj = _get_project_or_404(db, slug)
    existing = db.scalar(select(TaskItem).where(TaskItem.project_id == proj.id, TaskItem.code == payload.code))
    if existing:
        raise HTTPException(status_code=409, detail=f"Task code '{payload.code}' already exists in '{slug}'")
    task = TaskItem(project_id=proj.id, **payload.model_dump())
    db.add(task)
    db.commit()
    db.refresh(task)
    return task


@router.patch("/projects/{slug}/tasks/{task_id}", response_model=TaskOut)
def update_task(slug: str, task_id: int, payload: TaskUpdate, db: Session = Depends(get_db)):
    proj = _get_project_or_404(db, slug)
    task = db.scalar(select(TaskItem).where(TaskItem.project_id == proj.id, TaskItem.id == task_id))
    if task is None:
        raise HTTPException(status_code=404, detail="Task not found")
    for field, value in payload.model_dump(exclude_unset=True).items():
        setattr(task, field, value)
    db.commit()
    db.refresh(task)
    return task


@router.delete("/projects/{slug}/tasks/{task_id}", status_code=204)
def delete_task(slug: str, task_id: int, db: Session = Depends(get_db)):
    proj = _get_project_or_404(db, slug)
    task = db.scalar(select(TaskItem).where(TaskItem.project_id == proj.id, TaskItem.id == task_id))
    if task is None:
        raise HTTPException(status_code=404, detail="Task not found")
    db.delete(task)
    db.commit()


@router.post("/projects/{slug}/tasks/{task_id}/run", response_model=ActionOut, status_code=201)
def run_task_now(slug: str, task_id: int, payload: TaskRunIn | None = None, db: Session = Depends(get_db)):
    """对单条任务一键派发给本机 Runner 执行，无需绕道飞书卡片确认。"""
    proj = _get_project_or_404(db, slug)
    task = db.scalar(select(TaskItem).where(TaskItem.project_id == proj.id, TaskItem.id == task_id))
    if task is None:
        raise HTTPException(status_code=404, detail="Task not found")

    now = datetime.now(timezone.utc)
    if task.status in ("pending", "backlog", "deferred", "awaiting_approval"):
        task.status = "approved"

    mode = "build" if task.lane == "engineering" else "pulse"
    action_id = f"{slug}-task-{task.code.lower()}-{int(now.timestamp())}"
    if db.scalar(select(ApprovalAction).where(ApprovalAction.action_id == action_id)):
        action_id = f"{action_id}-{now.microsecond}"

    extra_focus = (payload.focus.strip() if payload and payload.focus else "")
    lane_cn = "产品与代码优化" if task.lane == "engineering" else "推广与发布计划"
    detail_lines = [
        f"定向任务：{task.code} · {task.title}",
        f"分类：{lane_cn} (Tier {task.tier} / P{task.priority})",
    ]
    if task.rationale:
        detail_lines.append(f"背景：{task.rationale}")
    if extra_focus:
        detail_lines.append(f"补充指令：{extra_focus}")

    action = ApprovalAction(
        action_id=action_id,
        project_id=proj.id,
        kind="manual_run",
        target_code=task.code,
        title=f"定向执行 {task.code} · {task.title}"[:240],
        summary=task.rationale or f"立即执行任务 {task.code}：{task.title}",
        detail="\n".join(detail_lines),
        reference_url=task.pr_url or proj.homepage_url or (f"https://github.com/{proj.repo}" if proj.repo else ""),
        buttons=[],
        status="resolved",
        choice=mode,
        choice_label=f"立即执行 {task.code}",
        resolved_via="web_ui",
        resolved_at=now,
        dispatch_status="queued",
        execution_result=f"已派发任务 {task.code}，等待本机 Runner 认领执行（1 分钟内）",
    )
    db.add(action)
    db.commit()
    db.refresh(action)
    return _action_to_out(db, action)


# --- Channels ---
@router.get("/projects/{slug}/channels", response_model=list[ChannelOut])
def list_channels(slug: str, db: Session = Depends(get_db)):
    proj = _get_project_or_404(db, slug)
    channels = db.scalars(
        select(ChannelState).where(ChannelState.project_id == proj.id).order_by(ChannelState.channel_key.asc())
    ).all()
    return [_channel_to_out(c) for c in channels]


@router.post("/projects/{slug}/channels", response_model=ChannelOut, status_code=201)
def create_channel(slug: str, payload: ChannelCreate, db: Session = Depends(get_db)):
    proj = _get_project_or_404(db, slug)
    if db.scalar(select(ChannelState).where(ChannelState.project_id == proj.id, ChannelState.channel_key == payload.channel_key)):
        raise HTTPException(status_code=409, detail="Channel key already exists")
    ch = ChannelState(project_id=proj.id, **payload.model_dump())
    db.add(ch)
    db.commit()
    db.refresh(ch)
    return _channel_to_out(ch)


@router.patch("/projects/{slug}/channels/{channel_key}", response_model=ChannelOut)
def update_channel(slug: str, channel_key: str, payload: ChannelUpdate, db: Session = Depends(get_db)):
    proj = _get_project_or_404(db, slug)
    ch = db.scalar(select(ChannelState).where(ChannelState.project_id == proj.id, ChannelState.channel_key == channel_key))
    if ch is None:
        raise HTTPException(status_code=404, detail="Channel not found")
    for field, value in payload.model_dump(exclude_unset=True).items():
        setattr(ch, field, value)
    db.commit()
    db.refresh(ch)
    return _channel_to_out(ch)


@router.post("/projects/{slug}/channels/{channel_key}/dispatch", response_model=ActionOut, status_code=201)
def dispatch_channel_publish(
    slug: str,
    channel_key: str,
    payload: ChannelDispatchIn | None = None,
    db: Session = Depends(get_db),
):
    """一键派发本机 Agent 自动前往指定渠道发布，发完后由 Agent 自动回填帖子链接并开启效果追踪。"""
    proj = _get_project_or_404(db, slug)
    ch = db.scalar(select(ChannelState).where(ChannelState.project_id == proj.id, ChannelState.channel_key == channel_key))
    if ch is None:
        raise HTTPException(status_code=404, detail="Channel not found")

    now = datetime.now(timezone.utc)
    action_id = f"{slug}-ch-{ch.channel_key}-{int(now.timestamp())}"
    if db.scalar(select(ApprovalAction).where(ApprovalAction.action_id == action_id)):
        action_id = f"{action_id}-{now.microsecond}"

    extra_focus = payload.focus.strip() if payload and payload.focus else ""
    detail_lines = [
        f"目标渠道：{ch.label} ({ch.channel_key})",
        f"渠道入口：{ch.url or '按项目推广手册查找'}",
        f"发布方式：{ch.mode}",
        "完成后请自动调用 Beacon /channels/{channel_key}/publish 回填帖子链接，用户无需手动填写。",
    ]
    if extra_focus:
        detail_lines.append(f"补充要求：{extra_focus}")

    action = ApprovalAction(
        action_id=action_id,
        project_id=proj.id,
        kind="manual_run",
        target_code=ch.channel_key,
        title=f"自动发布 · {ch.label}"[:240],
        summary=f"由 Agent 自动撰写/适配文案并发布至「{ch.label}」，发布成功后自动回填链接并开启 7 天数据追踪。",
        detail="\n".join(detail_lines),
        reference_url=ch.url or proj.homepage_url or "",
        buttons=[],
        status="resolved",
        choice="channel_publish",
        choice_label=f"自动发布至 {ch.label}",
        resolved_via="web_ui",
        resolved_at=now,
        dispatch_status="queued",
        execution_result=f"已派发「{ch.label}」自动发布任务，等待本机 Runner 认领执行（1 分钟内）",
    )
    db.add(action)
    db.commit()
    db.refresh(action)
    return _action_to_out(db, action)


@router.post("/projects/{slug}/channels/{channel_key}/publish", response_model=ChannelOut)
def mark_channel_published(slug: str, channel_key: str, payload: ChannelPublishIn, db: Session = Depends(get_db)):
    proj = _get_project_or_404(db, slug)
    ch = db.scalar(select(ChannelState).where(ChannelState.project_id == proj.id, ChannelState.channel_key == channel_key))
    if ch is None:
        raise HTTPException(status_code=404, detail="Channel not found")
    now = datetime.now(timezone.utc)
    ch.last_posted_at = now
    ch.last_post_url = payload.post_url

    latest = db.scalar(
        select(MetricSnapshot).where(MetricSnapshot.project_id == proj.id).order_by(desc(MetricSnapshot.recorded_at)).limit(1)
    )
    baseline_stars = latest.stars if latest else 0
    note = payload.event_note or f"发布至 {ch.label}"
    db.add(
        MetricSnapshot(
            project_id=proj.id,
            stars=baseline_stars,
            forks=latest.forks if latest else 0,
            open_issues=latest.open_issues if latest else 0,
            open_prs=latest.open_prs if latest else 0,
            license_spdx=latest.license_spdx if latest else "",
            site_ok=latest.site_ok if latest else True,
            site_latency_ms=latest.site_latency_ms if latest else 0,
            event_note=note,
            extra_metrics=latest.extra_metrics if latest and latest.extra_metrics else {},
        )
    )

    # Automatically create a PublishedPost tracking record (avoid duplicate URL)
    existing_post = db.scalar(
        select(PublishedPost).where(
            PublishedPost.project_id == proj.id,
            PublishedPost.post_url == payload.post_url,
        )
    )
    if existing_post is None:
        utm_base = str((proj.tracking_config or {}).get("utm_base_url") or proj.homepage_url or "")
        campaign = f"{proj.slug}_{now.strftime('%Y%m%d')}"
        utm_url = payload.utm_url.strip() or build_utm_url(utm_base, ch.channel_key, campaign)
        db.add(
            PublishedPost(
                project_id=proj.id,
                channel_key=ch.channel_key,
                title=payload.title.strip() or note,
                post_url=payload.post_url,
                utm_url=utm_url,
                published_at=now,
                tracking_status="active",
                tracking_until=now + timedelta(days=payload.track_days),
                baseline_stars=baseline_stars,
                notes=payload.event_note,
            )
        )

    db.commit()
    db.refresh(ch)
    return _channel_to_out(ch)


# --- Approval Actions ---
@router.get("/actions", response_model=list[ActionOut])
def list_all_actions(
    status: str | None = None,
    dispatch_status: str | None = None,
    project_slug: str | None = None,
    db: Session = Depends(get_db),
):
    stmt = select(ApprovalAction)
    if status:
        stmt = stmt.where(ApprovalAction.status == status)
    if dispatch_status:
        stmt = stmt.where(ApprovalAction.dispatch_status == dispatch_status)
    if project_slug:
        proj = _get_project_or_404(db, project_slug)
        stmt = stmt.where(ApprovalAction.project_id == proj.id)
    stmt = stmt.order_by(desc(ApprovalAction.created_at)).limit(100)
    return [_action_to_out(db, a) for a in db.scalars(stmt).all()]


@router.get("/actions/dispatch-queue", response_model=list[ActionOut])
def list_dispatch_queue(project_slug: str | None = None, limit: int = 10, db: Session = Depends(get_db)):
    """返回已审批通过、等待本机 Runner 认领执行的动作队列（按审批先后 FIFO）。"""
    stmt = select(ApprovalAction).where(
        ApprovalAction.status == "resolved",
        ApprovalAction.dispatch_status == "queued",
    )
    if project_slug:
        proj = _get_project_or_404(db, project_slug)
        stmt = stmt.where(ApprovalAction.project_id == proj.id)
    stmt = stmt.order_by(ApprovalAction.resolved_at.asc(), ApprovalAction.id.asc()).limit(max(1, min(limit, 50)))
    return [_action_to_out(db, a) for a in db.scalars(stmt).all()]


@router.post("/projects/{slug}/actions", response_model=ActionOut, status_code=201)
def create_action(slug: str, payload: ActionCreateIn, db: Session = Depends(get_db)):
    proj = _get_project_or_404(db, slug)
    action_id = payload.action_id or f"{slug}-{int(datetime.now(timezone.utc).timestamp())}"
    if db.scalar(select(ApprovalAction).where(ApprovalAction.action_id == action_id)):
        raise HTTPException(status_code=409, detail=f"Action '{action_id}' already exists")

    buttons_dicts = [b.model_dump() for b in payload.buttons]
    feishu_message_id = ""
    ns = get_or_create_notification_settings(db)
    allow_notify = bool(proj.notify_enabled and ns.notify_on_action_created)
    if payload.send_feishu_card and allow_notify:
        card_res = send_feishu_card(
            action_id=action_id,
            project_slug=proj.slug,
            project_name=proj.name,
            kind=payload.kind,
            target_code=payload.target_code,
            title=payload.title,
            summary=payload.summary,
            detail=payload.detail,
            reference_url=payload.reference_url,
            buttons=buttons_dicts,
            db=db,
        )
        feishu_message_id = str(card_res.get("message_id") or "")
        if payload.also_remind:
            send_reminders(
                f"[{proj.name}] {payload.title}",
                f"{(payload.summary or payload.title)[:110]}（请到飞书卡片或 Beacon 看板放行）",
                payload.reference_url,
                db=db,
            )

    action = ApprovalAction(
        action_id=action_id,
        project_id=proj.id,
        kind=payload.kind,
        target_code=payload.target_code,
        title=payload.title,
        summary=payload.summary,
        detail=payload.detail,
        reference_url=payload.reference_url,
        buttons=buttons_dicts,
        feishu_message_id=feishu_message_id,
        status="pending",
    )
    db.add(action)
    db.commit()
    db.refresh(action)
    return _action_to_out(db, action)


@router.post("/actions/{action_id}/resolve", response_model=ActionOut)
def resolve_action(action_id: str, payload: ActionResolveIn, db: Session = Depends(get_db)):
    action = db.scalar(select(ApprovalAction).where(ApprovalAction.action_id == action_id))
    if action is None:
        raise HTTPException(status_code=404, detail="Action not found")
    updated = resolve_action_in_db(
        db,
        action,
        choice=payload.choice,
        choice_label=payload.choice_label or payload.choice,
        resolved_via=payload.resolved_via,
        extra=payload.extra,
        trigger_side_effects=(payload.resolved_via != "test_silent"),
    )
    return _action_to_out(db, updated)


@router.post("/actions/{action_id}/claim", response_model=ActionOut)
def claim_action(action_id: str, payload: ActionClaimIn, db: Session = Depends(get_db)):
    """本机 Runner 原子认领待执行动作（queued -> running），防止并发重复执行。"""
    action = db.scalar(select(ApprovalAction).where(ApprovalAction.action_id == action_id))
    if action is None:
        raise HTTPException(status_code=404, detail="Action not found")
    if action.status != "resolved":
        raise HTTPException(status_code=409, detail="Action is not resolved yet")
    if action.dispatch_status != "queued":
        raise HTTPException(status_code=409, detail=f"Action dispatch_status is '{action.dispatch_status}', not 'queued'")
    action.dispatch_status = "running"
    action.dispatch_runner = payload.runner_id or "local-runner"
    if payload.conversation_id:
        action.dispatch_conversation_id = payload.conversation_id
    action.dispatched_at = datetime.now(timezone.utc)
    action.execution_result = payload.note or f"已由 {action.dispatch_runner} 认领执行"
    db.commit()
    db.refresh(action)
    return _action_to_out(db, action)


@router.post("/actions/{action_id}/complete", response_model=ActionOut)
def complete_action(action_id: str, payload: ActionCompleteIn, db: Session = Depends(get_db)):
    """本机 Runner / Agent 回报执行结果（done / failed），可选自动推送飞书/Bark 回执。"""
    action = db.scalar(select(ApprovalAction).where(ApprovalAction.action_id == action_id))
    if action is None:
        raise HTTPException(status_code=404, detail="Action not found")
    action.dispatch_status = "done" if payload.success else "failed"
    action.completed_at = datetime.now(timezone.utc)
    if payload.result:
        action.execution_result = payload.result
    if payload.execution_url:
        action.execution_url = payload.execution_url
    if payload.conversation_id:
        action.dispatch_conversation_id = payload.conversation_id
    db.commit()
    db.refresh(action)

    if payload.notify:
        proj = db.get(Project, action.project_id)
        ns = get_or_create_notification_settings(db)
        if (proj is None or proj.notify_enabled) and ns.notify_on_action_completed:
            prefix = f"[{proj.name}] " if proj else ""
            icon = "✅ 执行完成" if payload.success else "❌ 执行失败"
            body = payload.result or f"{action.title}（{action.choice_label or action.choice}）"
            send_reminders(f"{prefix}{icon} · {action.title}", body[:180], payload.execution_url or action.reference_url, db=db)

    return _action_to_out(db, action)


# --- Manual Trigger ---
MANUAL_TRIGGER_META: dict[str, tuple[str, str]] = {
    "blitz": ("集中铺量冲刺 · 多渠道批量发布", "一次性推进当前所有可发布的高价值推广渠道，遇登录卡点汇总通知并自动顺延"),
    "pulse": ("推广巡检与日常发帖", "采集 GitHub/官网指标、整理用户反馈并推进下一批可用推广渠道"),
    "build": ("代码优化提 PR", "从产品与代码优化列表认领高优先级任务，独立分支实现验收并提 PR"),
    "review": ("数据复盘与排期调整", "复盘近期流量、Star 与反馈归因，重排后续优化与推广优先级"),
    "optimize_loop": ("一键产品优化", "盘点项目痛点、选定最高 ROI 改进项、独立分支实现验收并提 PR"),
}


@router.post("/projects/{slug}/trigger", response_model=ActionOut, status_code=201)
def trigger_manual_run(slug: str, payload: ManualTriggerIn, db: Session = Depends(get_db)):
    """从 Web 看板一键派发本机 Agent 立即执行（1 分钟内由 beacon-action-dispatcher 认领）。"""
    proj = _get_project_or_404(db, slug)
    default_title, default_summary = MANUAL_TRIGGER_META[payload.mode]
    now = datetime.now(timezone.utc)
    action_id = f"{slug}-run-{payload.mode}-{int(now.timestamp())}"
    if db.scalar(select(ApprovalAction).where(ApprovalAction.action_id == action_id)):
        action_id = f"{action_id}-{now.microsecond}"

    action = ApprovalAction(
        action_id=action_id,
        project_id=proj.id,
        kind="manual_run",
        target_code=payload.mode,
        title=(payload.title or default_title).strip()[:240],
        summary=default_summary,
        detail=payload.focus.strip(),
        reference_url=proj.homepage_url or (f"https://github.com/{proj.repo}" if proj.repo else ""),
        buttons=[],
        status="resolved",
        choice=payload.mode,
        choice_label=default_title,
        resolved_via="web_ui",
        resolved_at=now,
        dispatch_status="queued",
        execution_result="已从 Web 看板手动触发，等待本机 Runner 认领执行（1 分钟内）",
    )
    db.add(action)
    db.commit()
    db.refresh(action)
    return _action_to_out(db, action)


# --- Notification Settings ---
def _notification_settings_out(db: Session) -> NotificationSettingsOut:
    row = get_or_create_notification_settings(db)
    ready = get_channel_readiness()
    return NotificationSettingsOut(
        feishu_enabled=bool(row.feishu_enabled),
        bark_enabled=bool(row.bark_enabled),
        dingtalk_enabled=bool(row.dingtalk_enabled),
        notify_on_action_created=bool(row.notify_on_action_created),
        notify_on_action_completed=bool(row.notify_on_action_completed),
        feishu_configured=ready["feishu_configured"],
        bark_configured=ready["bark_configured"],
        dingtalk_configured=ready["dingtalk_configured"],
        updated_at=row.updated_at,
    )


@router.get("/settings/notifications", response_model=NotificationSettingsOut)
def get_notification_settings_api(db: Session = Depends(get_db)):
    return _notification_settings_out(db)


@router.patch("/settings/notifications", response_model=NotificationSettingsOut)
def update_notification_settings_api(payload: NotificationSettingsUpdate, db: Session = Depends(get_db)):
    row = get_or_create_notification_settings(db)
    for field, value in payload.model_dump(exclude_unset=True).items():
        setattr(row, field, bool(value))
    db.commit()
    db.refresh(row)
    return _notification_settings_out(db)


@router.post("/settings/notifications/test")
def test_notification_api(payload: NotificationTestIn, db: Session = Depends(get_db)) -> dict[str, Any]:
    title = "[Beacon] 通知渠道连通性测试"
    body = payload.message.strip() or "这是一条来自 Beacon 控制面的测试通知，收到即表示该渠道工作正常。"
    results: list[dict[str, Any]] = []
    if payload.channel in ("feishu", "all"):
        results.append(send_feishu_text(title, body, db=db, ignore_toggle=(payload.channel == "feishu")))
    if payload.channel in ("bark", "dingtalk", "all"):
        sub = ["bark", "dingtalk"] if payload.channel == "all" else [payload.channel]
        results.extend(send_reminders(title, body, channels=sub, db=db, ignore_toggle=(payload.channel != "all")))
    ok = any(r.get("status") == "sent" for r in results)
    return {"ok": ok, "results": results}


@router.post("/actions/{action_id}/requeue", response_model=ActionOut)
def requeue_action(action_id: str, payload: ActionRequeueIn | None = None, db: Session = Depends(get_db)):
    """将已审批但未执行或失败的动作重新放回本机派发队列。"""
    action = db.scalar(select(ApprovalAction).where(ApprovalAction.action_id == action_id))
    if action is None:
        raise HTTPException(status_code=404, detail="Action not found")
    if action.status != "resolved":
        raise HTTPException(status_code=409, detail="Only resolved actions can be requeued")
    action.dispatch_status = "queued"
    action.dispatched_at = None
    action.completed_at = None
    action.execution_result = (payload.note if payload and payload.note else "已手动重新加入本机执行队列")
    db.commit()
    db.refresh(action)
    return _action_to_out(db, action)


# --- Metrics & Feedback ---
@router.get("/projects/{slug}/metrics", response_model=list[MetricOut])
def list_metrics(slug: str, limit: int = 60, db: Session = Depends(get_db)):
    proj = _get_project_or_404(db, slug)
    rows = db.scalars(
        select(MetricSnapshot)
        .where(MetricSnapshot.project_id == proj.id)
        .order_by(MetricSnapshot.recorded_at.asc())
        .limit(limit)
    ).all()
    return rows


@router.post("/projects/{slug}/metrics", response_model=MetricOut, status_code=201)
def record_metric(slug: str, payload: MetricCreateIn, db: Session = Depends(get_db)):
    proj = _get_project_or_404(db, slug)
    snap = MetricSnapshot(project_id=proj.id, **payload.model_dump())
    db.add(snap)
    db.commit()
    db.refresh(snap)
    return snap


@router.post("/projects/{slug}/collect", response_model=MetricOut)
def trigger_collect(slug: str, db: Session = Depends(get_db)):
    proj = _get_project_or_404(db, slug)
    data = collect_project_metrics(proj.repo, proj.homepage_url, proj.tracking_config or {})
    synced_prs = sync_project_prs_in_db(db, proj)
    if synced_prs:
        extra = dict(data.get("extra_metrics") or {})
        extra["synced_prs"] = synced_prs
        data["extra_metrics"] = extra
    snap = MetricSnapshot(project_id=proj.id, **data)
    db.add(snap)
    db.commit()
    db.refresh(snap)
    return snap


@router.get("/projects/{slug}/feedback", response_model=list[FeedbackOut])
def list_feedback(slug: str, status: str | None = None, db: Session = Depends(get_db)):
    proj = _get_project_or_404(db, slug)
    stmt = select(FeedbackEntry).where(FeedbackEntry.project_id == proj.id)
    if status:
        stmt = stmt.where(FeedbackEntry.status == status)
    return db.scalars(stmt.order_by(desc(FeedbackEntry.created_at))).all()


@router.post("/projects/{slug}/feedback", response_model=FeedbackOut, status_code=201)
def create_feedback(slug: str, payload: FeedbackCreateIn, db: Session = Depends(get_db)):
    proj = _get_project_or_404(db, slug)
    fb = FeedbackEntry(project_id=proj.id, **payload.model_dump())
    db.add(fb)
    db.commit()
    db.refresh(fb)
    return fb


@router.patch("/projects/{slug}/feedback/{feedback_id}", response_model=FeedbackOut)
def update_feedback(slug: str, feedback_id: int, payload: FeedbackUpdateIn, db: Session = Depends(get_db)):
    proj = _get_project_or_404(db, slug)
    fb = db.scalar(select(FeedbackEntry).where(FeedbackEntry.project_id == proj.id, FeedbackEntry.id == feedback_id))
    if fb is None:
        raise HTTPException(status_code=404, detail="Feedback not found")
    for field, value in payload.model_dump(exclude_unset=True).items():
        setattr(fb, field, value)
    db.commit()
    db.refresh(fb)
    return fb


@router.delete("/projects/{slug}/feedback/{feedback_id}", status_code=204)
def delete_feedback(slug: str, feedback_id: int, db: Session = Depends(get_db)):
    proj = _get_project_or_404(db, slug)
    fb = db.scalar(select(FeedbackEntry).where(FeedbackEntry.project_id == proj.id, FeedbackEntry.id == feedback_id))
    if fb is None:
        raise HTTPException(status_code=404, detail="Feedback not found")
    db.delete(fb)
    db.commit()


@router.post("/projects/{slug}/feedback/{feedback_id}/promote")
def promote_feedback_to_task(
    slug: str,
    feedback_id: int,
    payload: FeedbackPromoteIn,
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """一键将用户反馈转为待办任务，标记反馈为已转任务，可选立即派发给本机 Runner。"""
    proj = _get_project_or_404(db, slug)
    fb = db.scalar(select(FeedbackEntry).where(FeedbackEntry.project_id == proj.id, FeedbackEntry.id == feedback_id))
    if fb is None:
        raise HTTPException(status_code=404, detail="Feedback not found")

    code = payload.code.strip().upper() or _next_task_code(db, proj.id, payload.lane)
    if db.scalar(select(TaskItem).where(TaskItem.project_id == proj.id, TaskItem.code == code)):
        code = _next_task_code(db, proj.id, payload.lane)

    title = payload.title.strip() or fb.content.strip().splitlines()[0][:120]
    rationale_parts = [f"来自反馈池 [{fb.category}]（来源：{fb.source}）", fb.content.strip()]
    if fb.source_url:
        rationale_parts.append(f"原链接：{fb.source_url}")

    task = TaskItem(
        project_id=proj.id,
        code=code,
        lane=payload.lane,
        tier=payload.tier,
        priority=payload.priority,
        title=title,
        status="approved" if payload.dispatch_now else "pending",
        rationale="\n".join(rationale_parts),
    )
    db.add(task)
    fb.status = "triaged"
    fb.linked_task_code = code

    created_action: ApprovalAction | None = None
    if payload.dispatch_now:
        now = datetime.now(timezone.utc)
        mode = "build" if payload.lane == "engineering" else "pulse"
        action_id = f"{slug}-fb-{fb.id}-{code.lower()}-{int(now.timestamp())}"
        created_action = ApprovalAction(
            action_id=action_id,
            project_id=proj.id,
            kind="manual_run",
            target_code=code,
            title=f"反馈转执行 {code} · {title}"[:240],
            summary=f"用户反馈（{fb.source}）：{fb.content[:140]}",
            detail="\n".join(rationale_parts),
            reference_url=fb.source_url or proj.homepage_url or "",
            buttons=[],
            status="resolved",
            choice=mode,
            choice_label=f"反馈转执行 {code}",
            resolved_via="web_ui",
            resolved_at=now,
            dispatch_status="queued",
            execution_result=f"已由反馈 #{fb.id} 生成 {code} 并派发给本机 Runner",
        )
        db.add(created_action)

    db.commit()
    db.refresh(fb)
    db.refresh(task)
    if created_action is not None:
        db.refresh(created_action)

    return {
        "feedback": FeedbackOut.model_validate(fb).model_dump(mode="json"),
        "task": TaskOut.model_validate(task).model_dump(mode="json"),
        "action": _action_to_out(db, created_action).model_dump(mode="json") if created_action else None,
    }


# --- Published Posts & Content Tracking ---
@router.get("/projects/{slug}/posts", response_model=list[PostOut])
def list_posts(slug: str, tracking_status: str | None = None, db: Session = Depends(get_db)):
    proj = _get_project_or_404(db, slug)
    stmt = select(PublishedPost).where(PublishedPost.project_id == proj.id)
    if tracking_status:
        stmt = stmt.where(PublishedPost.tracking_status == tracking_status)
    posts = db.scalars(stmt.order_by(desc(PublishedPost.published_at))).all()
    channels = db.scalars(select(ChannelState).where(ChannelState.project_id == proj.id)).all()
    label_map = {c.channel_key: c.label for c in channels}
    return [_post_to_out(db, p, label_map) for p in posts]


@router.post("/projects/{slug}/posts", response_model=PostOut, status_code=201)
def create_post(slug: str, payload: PostCreateIn, db: Session = Depends(get_db)):
    proj = _get_project_or_404(db, slug)
    now = _ensure_utc(payload.published_at) or datetime.now(timezone.utc)
    latest = db.scalar(
        select(MetricSnapshot).where(MetricSnapshot.project_id == proj.id).order_by(desc(MetricSnapshot.recorded_at)).limit(1)
    )
    baseline_stars = latest.stars if latest else 0

    utm_base = str((proj.tracking_config or {}).get("utm_base_url") or proj.homepage_url or "")
    campaign = f"{proj.slug}_{now.strftime('%Y%m%d')}"
    utm_url = payload.utm_url.strip() or build_utm_url(utm_base, payload.channel_key, campaign)

    ch = db.scalar(
        select(ChannelState).where(
            ChannelState.project_id == proj.id,
            ChannelState.channel_key == payload.channel_key,
        )
    )
    title = payload.title.strip() or f"发布至 {ch.label if ch else payload.channel_key}"

    post = PublishedPost(
        project_id=proj.id,
        channel_key=payload.channel_key,
        title=title,
        post_url=payload.post_url.strip(),
        utm_url=utm_url,
        published_at=now,
        tracking_status="active",
        tracking_until=now + timedelta(days=payload.track_days),
        baseline_stars=baseline_stars,
        notes=payload.notes.strip(),
    )
    db.add(post)

    if payload.update_channel and ch is not None:
        ch.last_posted_at = now
        ch.last_post_url = post.post_url
        db.add(
            MetricSnapshot(
                project_id=proj.id,
                stars=baseline_stars,
                forks=latest.forks if latest else 0,
                open_issues=latest.open_issues if latest else 0,
                open_prs=latest.open_prs if latest else 0,
                license_spdx=latest.license_spdx if latest else "",
                site_ok=latest.site_ok if latest else True,
                site_latency_ms=latest.site_latency_ms if latest else 0,
                event_note=title[:200],
                extra_metrics=latest.extra_metrics if latest and latest.extra_metrics else {},
            )
        )

    db.commit()
    db.refresh(post)
    return _post_to_out(db, post)


@router.patch("/projects/{slug}/posts/{post_id}", response_model=PostOut)
def update_post(slug: str, post_id: int, payload: PostUpdateIn, db: Session = Depends(get_db)):
    proj = _get_project_or_404(db, slug)
    post = db.scalar(select(PublishedPost).where(PublishedPost.project_id == proj.id, PublishedPost.id == post_id))
    if post is None:
        raise HTTPException(status_code=404, detail="Post not found")
    for field, value in payload.model_dump(exclude_unset=True).items():
        setattr(post, field, value)
    db.commit()
    db.refresh(post)
    return _post_to_out(db, post)


@router.delete("/projects/{slug}/posts/{post_id}", status_code=204)
def delete_post(slug: str, post_id: int, db: Session = Depends(get_db)):
    proj = _get_project_or_404(db, slug)
    post = db.scalar(select(PublishedPost).where(PublishedPost.project_id == proj.id, PublishedPost.id == post_id))
    if post is None:
        raise HTTPException(status_code=404, detail="Post not found")
    db.delete(post)
    db.commit()


@router.get("/projects/{slug}/posts/{post_id}/snapshots", response_model=list[PostSnapshotOut])
def list_post_snapshots(slug: str, post_id: int, db: Session = Depends(get_db)):
    proj = _get_project_or_404(db, slug)
    post = db.scalar(select(PublishedPost).where(PublishedPost.project_id == proj.id, PublishedPost.id == post_id))
    if post is None:
        raise HTTPException(status_code=404, detail="Post not found")
    return db.scalars(
        select(PostMetricSnapshot)
        .where(PostMetricSnapshot.post_id == post.id)
        .order_by(PostMetricSnapshot.recorded_at.asc())
    ).all()


@router.post("/projects/{slug}/posts/{post_id}/snapshots", response_model=PostOut, status_code=201)
def add_post_snapshot(slug: str, post_id: int, payload: PostSnapshotCreateIn, db: Session = Depends(get_db)):
    proj = _get_project_or_404(db, slug)
    post = db.scalar(select(PublishedPost).where(PublishedPost.project_id == proj.id, PublishedPost.id == post_id))
    if post is None:
        raise HTTPException(status_code=404, detail="Post not found")
    extra = dict(payload.extra_data or {})
    if payload.new_comments:
        extra["recent_comments"] = payload.new_comments
    record_post_snapshot_in_db(
        db,
        post,
        is_alive=payload.is_alive,
        views=payload.views,
        likes=payload.likes,
        bookmarks=payload.bookmarks,
        comments=payload.comments,
        shares=payload.shares,
        clicks=payload.clicks,
        extra_data=extra,
        new_comments=payload.new_comments,
        sync_comments_to_feedback=payload.sync_comments_to_feedback,
    )
    return _post_to_out(db, post)


@router.post("/projects/{slug}/posts/{post_id}/collect", response_model=PostOut)
def collect_single_post(slug: str, post_id: int, db: Session = Depends(get_db)):
    proj = _get_project_or_404(db, slug)
    post = db.scalar(select(PublishedPost).where(PublishedPost.project_id == proj.id, PublishedPost.id == post_id))
    if post is None:
        raise HTTPException(status_code=404, detail="Post not found")

    res = collect_post_metrics_from_web(post.post_url)
    if res.get("supported"):
        record_post_snapshot_in_db(
            db,
            post,
            is_alive=bool(res.get("is_alive", True)),
            views=int(res.get("views") or 0),
            likes=int(res.get("likes") or 0),
            bookmarks=int(res.get("bookmarks") or 0),
            comments=int(res.get("comments") or 0),
            shares=int(res.get("shares") or 0),
            extra_data=res.get("extra_data") or {},
            title=str(res.get("title") or ""),
            error_note=str(res.get("error") or ""),
        )
    else:
        post.last_checked_at = datetime.now(timezone.utc)
        post.last_error = str(res.get("error") or "该平台暂不支持免登录自动回采")
        db.commit()
        db.refresh(post)
    return _post_to_out(db, post)


@router.post("/projects/{slug}/posts/collect-all")
def collect_all_active_posts(slug: str, db: Session = Depends(get_db)) -> dict[str, Any]:
    proj = _get_project_or_404(db, slug)
    posts = db.scalars(
        select(PublishedPost).where(
            PublishedPost.project_id == proj.id,
            PublishedPost.tracking_status == "active",
        )
    ).all()
    collected = 0
    skipped = 0
    for post in posts:
        if not supports_auto_collect(post.post_url):
            skipped += 1
            continue
        res = collect_post_metrics_from_web(post.post_url)
        if res.get("supported"):
            record_post_snapshot_in_db(
                db,
                post,
                is_alive=bool(res.get("is_alive", True)),
                views=int(res.get("views") or 0),
                likes=int(res.get("likes") or 0),
                bookmarks=int(res.get("bookmarks") or 0),
                comments=int(res.get("comments") or 0),
                shares=int(res.get("shares") or 0),
                extra_data=res.get("extra_data") or {},
                title=str(res.get("title") or ""),
                error_note=str(res.get("error") or ""),
            )
            collected += 1
        else:
            skipped += 1
    return {"ok": True, "collected": collected, "skipped": skipped, "total_active": len(posts)}


# --- Import existing ops directory (e.g., C:\codespace\bbtalk-ops) ---
@router.post("/import/ops-dir", response_model=ProjectDetail)
def import_ops_dir(payload: OpsImportIn, db: Session = Depends(get_db)):
    ops_path = Path(payload.ops_dir)
    state_file = ops_path / "state.json"
    if not state_file.exists():
        raise HTTPException(status_code=404, detail=f"state.json not found in {ops_path}")

    state = json.loads(state_file.read_text(encoding="utf-8"))
    proj_cfg = state.get("project", {})
    facts_file = ops_path / "facts.md"
    facts_md = facts_file.read_text(encoding="utf-8") if facts_file.exists() else ""

    proj = db.scalar(select(Project).where(Project.slug == payload.slug))
    if proj is None:
        proj = Project(
            slug=payload.slug,
            name=proj_cfg.get("name", payload.slug),
            repo=proj_cfg.get("repo", ""),
            local_path=proj_cfg.get("local_path") or proj_cfg.get("local_repo_path", ""),
            homepage_url=proj_cfg.get("homepage", ""),
            phase=state.get("phase", "seed-launch"),
            autonomy_mode=state.get("autonomy_mode", "autonomous_first"),
            facts_md=facts_md,
        )
        db.add(proj)
        db.flush()
    else:
        proj.facts_md = facts_md or proj.facts_md
        proj.phase = state.get("phase", proj.phase)

    # Import channels
    for ch_key, ch in (state.get("channels") or {}).items():
        existing_ch = db.scalar(
            select(ChannelState).where(ChannelState.project_id == proj.id, ChannelState.channel_key == ch_key)
        )
        if existing_ch is None:
            db.add(
                ChannelState(
                    project_id=proj.id,
                    channel_key=ch_key,
                    label=ch.get("label", ch_key),
                    url=ch.get("url", ""),
                    mode=ch.get("mode", "autonomous_browser_with_handoff"),
                    cooldown_days=int(ch.get("cooldown_days") or 30),
                    status=ch.get("status", "ready"),
                    last_post_url=ch.get("last_post_url") or "",
                )
            )

    # Import engineering & growth tasks
    for lane, key in [("engineering", "engineering_queue"), ("growth", "growth_queue")]:
        for t in state.get(key) or []:
            code = str(t.get("id") or "")
            if not code:
                continue
            existing_t = db.scalar(select(TaskItem).where(TaskItem.project_id == proj.id, TaskItem.code == code))
            if existing_t is None:
                db.add(
                    TaskItem(
                        project_id=proj.id,
                        code=code,
                        lane=lane,
                        tier=int(t.get("tier") or 1),
                        priority=int(t.get("priority") or 10),
                        title=str(t.get("title") or code),
                        status=str(t.get("status") or "pending"),
                        channel_key=str(t.get("channel") or ""),
                        branch=str(t.get("branch") or ""),
                        pr_url=str(t.get("pr_url") or ""),
                        artifact_path=str(t.get("proposal_path") or t.get("output_path") or ""),
                        rationale=str(t.get("rationale") or ""),
                        selected_option=str(t.get("selected_option") or ""),
                    )
                )

    # Import metrics.jsonl
    metrics_file = ops_path / "metrics.jsonl"
    if metrics_file.exists() and not db.scalar(select(MetricSnapshot.id).where(MetricSnapshot.project_id == proj.id)):
        for line in metrics_file.read_text(encoding="utf-8").splitlines():
            if not line.strip():
                continue
            row = json.loads(line)
            repo_m = row.get("repo", {})
            probes = row.get("health", {}).get("probes", [])
            db.add(
                MetricSnapshot(
                    project_id=proj.id,
                    recorded_at=datetime.fromisoformat(row["ts"].replace("Z", "+00:00")) if row.get("ts") else datetime.now(timezone.utc),
                    stars=int(repo_m.get("stars") or 0),
                    forks=int(repo_m.get("forks") or 0),
                    open_issues=int(repo_m.get("open_issues") or 0),
                    open_prs=int(repo_m.get("open_prs") or 0),
                    license_spdx=str(repo_m.get("license") or ""),
                    site_ok=bool(row.get("health", {}).get("all_ok", True)),
                    site_latency_ms=int(probes[0].get("latency_ms", 0)) if probes else 0,
                )
            )

    # Import actions/pending.json
    pending_file = ops_path / "actions" / "pending.json"
    if pending_file.exists():
        pending_map = json.loads(pending_file.read_text(encoding="utf-8"))
        for aid, a in pending_map.items():
            if db.scalar(select(ApprovalAction).where(ApprovalAction.action_id == aid)):
                continue
            resolved_at = None
            if a.get("resolved_at"):
                try:
                    resolved_at = datetime.fromisoformat(a["resolved_at"].replace("Z", "+00:00"))
                except ValueError:
                    resolved_at = None
            db.add(
                ApprovalAction(
                    action_id=aid,
                    project_id=proj.id,
                    kind=a.get("kind", "generic"),
                    target_code=a.get("target_id", ""),
                    title=a.get("title", aid),
                    summary=a.get("summary", ""),
                    reference_url=a.get("url", ""),
                    buttons=a.get("buttons", []),
                    feishu_message_id=a.get("message_id", ""),
                    status=a.get("status", "pending"),
                    choice=a.get("choice", ""),
                    choice_label=a.get("choice_label", ""),
                    resolved_via="feishu_card" if a.get("status") == "resolved" else "",
                    resolved_at=resolved_at,
                )
            )

    # Import inbox/feedback.md bullet entries
    fb_file = ops_path / "inbox" / "feedback.md"
    if fb_file.exists() and not db.scalar(select(FeedbackEntry.id).where(FeedbackEntry.project_id == proj.id)):
        for line in fb_file.read_text(encoding="utf-8").splitlines():
            m = re.match(r"^-\s+`\[(bug|conversion_blocker|feature_request|testimonial)\]`\s+(.+)$", line.strip())
            if m:
                db.add(
                    FeedbackEntry(
                        project_id=proj.id,
                        category=m.group(1),
                        source="ops-import",
                        content=m.group(2),
                        status="resolved" if "E1" in m.group(2) else "open",
                    )
                )

    db.commit()
    db.refresh(proj)
    return _project_to_summary(db, proj, include_facts=True)
