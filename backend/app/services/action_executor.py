from __future__ import annotations

import logging
import threading
from datetime import datetime, timezone
from typing import Any

import httpx
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..config import settings
from ..database import SessionLocal
from ..models import ApprovalAction, ChannelState, Project, TaskItem
from .notifier import send_reminders

logger = logging.getLogger("beacon.actions")


def resolve_action_in_db(
    db: Session,
    action: ApprovalAction,
    *,
    choice: str,
    choice_label: str,
    resolved_via: str,
    extra: dict[str, Any] | None = None,
    trigger_side_effects: bool = True,
) -> ApprovalAction:
    """幂等更新审批动作、同步任务/渠道状态，并写入执行派发队列；Web 看板与飞书卡片共用此逻辑。"""
    if action.status == "resolved":
        return action

    now = datetime.now(timezone.utc)
    action.status = "resolved"
    action.choice = choice
    action.choice_label = choice_label or choice
    action.resolved_via = resolved_via
    action.resolved_at = now

    project = db.get(Project, action.project_id)
    task = None
    if action.target_code:
        task = db.scalar(
            select(TaskItem).where(
                TaskItem.project_id == action.project_id,
                TaskItem.code == action.target_code,
            )
        )

    if task is not None:
        if action.kind == "approve_proposal":
            task.status = "deferred" if choice in ("defer", "reject") else "approved"
            task.selected_option = choice
        elif action.kind == "approve_growth":
            task.status = "deferred" if choice in ("defer", "skip", "reject") else "approved"
            task.selected_option = choice
        elif action.kind == "merge_pr" and choice == "merge":
            task.status = "merging"

    if action.kind == "channel_handoff" and action.target_code:
        ch = db.scalar(
            select(ChannelState).where(
                ChannelState.project_id == action.project_id,
                ChannelState.channel_key == action.target_code,
            )
        )
        if ch is not None:
            if choice in ("skip_blocked", "no_account", "invite_required"):
                ch.status = "blocked_account"
                ch.notes = f"通过审批标记跳过：{choice_label or choice}"
            elif choice == "pause":
                ch.status = "paused"
                ch.notes = "通过审批暂缓"
            elif choice == "resume":
                ch.status = "ready"
                ch.notes = "用户已完成登录/验证，等待本机 Runner 续跑"

    should_run_server_merge = False
    if action.kind == "channel_handoff":
        if choice == "resume":
            action.dispatch_status = "queued"
            action.execution_result = "已进入本机执行队列，等待 Runner 接单续跑"
        elif choice in ("skip_blocked", "no_account", "invite_required"):
            action.dispatch_status = "queued"
            action.execution_result = "已标记跳过当前渠道，等待 Runner 自动切换下一棒"
        else:
            action.dispatch_status = "done"
            action.completed_at = now
            action.execution_result = f"已更新渠道状态：{choice_label or choice}"
    elif action.kind in ("approve_proposal", "approve_growth"):
        if choice in ("defer", "skip", "reject"):
            action.dispatch_status = "done"
            action.completed_at = now
            action.execution_result = f"已按审批意见暂缓/跳过：{choice_label or choice}"
        else:
            action.dispatch_status = "queued"
            action.execution_result = "已批准，等待本机 Runner 自动认领执行"
    elif action.kind == "merge_pr":
        if choice == "merge":
            if trigger_side_effects and settings.github_token.strip():
                action.dispatch_status = "running"
                action.dispatch_runner = "beacon-server"
                action.dispatched_at = now
                action.execution_result = "Beacon 服务端正在通过 GitHub API 合并 PR..."
                should_run_server_merge = True
            else:
                action.dispatch_status = "queued"
                action.execution_result = "已批准合并，等待本机 Runner 执行"
        else:
            action.dispatch_status = "done"
            action.completed_at = now
            action.execution_result = f"已取消合并：{choice_label or choice}"
    elif action.kind == "submit_code":
        action.dispatch_status = "queued"
        action.execution_result = "已回传验证码，等待本机 Runner 继续执行"
    else:
        action.dispatch_status = "done"
        action.completed_at = now
        action.execution_result = f"已记录决定：{choice_label or choice}"

    db.commit()
    db.refresh(action)

    if should_run_server_merge and project is not None:
        threading.Thread(
            target=_run_server_pr_merge,
            args=(action.action_id, project.repo, project.slug, action.target_code, extra or {}),
            daemon=True,
        ).start()

    return action


def _run_server_pr_merge(
    action_id: str,
    repo: str,
    project_slug: str,
    target_code: str,
    extra: dict[str, Any],
) -> None:
    pr_num = str(extra.get("pr_number") or target_code).lstrip("#")
    merged = False
    err_msg = ""
    pr_url = f"https://github.com/{repo}/pull/{pr_num}" if pr_num else ""
    try:
        if not pr_num:
            err_msg = "缺少 PR 编号"
        else:
            headers = {
                "Accept": "application/vnd.github+json",
                "Authorization": f"Bearer {settings.github_token.strip()}",
                "User-Agent": "Beacon-ControlPlane",
            }
            with httpx.Client(timeout=20.0) as client:
                r = client.put(
                    f"https://api.github.com/repos/{repo}/pulls/{pr_num}/merge",
                    headers=headers,
                    json={"merge_method": "squash"},
                )
                if r.status_code in (200, 201):
                    merged = True
                else:
                    err_msg = r.text[:200]
    except Exception as exc:
        logger.exception("server pr merge error: %s", exc)
        err_msg = str(exc)[:200]

    db = SessionLocal()
    project_notify_enabled = True
    try:
        action = db.scalar(select(ApprovalAction).where(ApprovalAction.action_id == action_id))
        if action is not None:
            proj = db.get(Project, action.project_id)
            if proj is not None:
                project_notify_enabled = bool(proj.notify_enabled)
            action.completed_at = datetime.now(timezone.utc)
            action.execution_url = pr_url
            if merged:
                action.dispatch_status = "done"
                action.execution_result = f"PR #{pr_num} 已通过 GitHub API 完成 squash merge"
                if action.target_code:
                    task = db.scalar(
                        select(TaskItem).where(
                            TaskItem.project_id == action.project_id,
                            TaskItem.code == action.target_code,
                        )
                    )
                    if task is not None:
                        task.status = "merged"
            else:
                action.dispatch_status = "failed"
                action.execution_result = f"PR #{pr_num} 合并失败：{err_msg}"
            db.commit()
    finally:
        db.close()

    if project_notify_enabled:
        if merged:
            send_reminders(f"[{project_slug}] PR #{pr_num} 已自动合并", "已按审批放行完成 squash merge。", pr_url)
        else:
            send_reminders(f"[{project_slug}] PR #{pr_num} 合并失败", err_msg or "未知错误", pr_url)
