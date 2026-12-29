from __future__ import annotations

import logging
import subprocess
import threading
from datetime import datetime, timezone
from typing import Any

import httpx
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..config import settings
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
    """幂等更新审批动作并同步对应任务状态；Web 看板与飞书卡片共用此逻辑。"""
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
                ch.notes = f"通过飞书卡片标记跳过：{choice_label or choice}"
            elif choice == "pause":
                ch.status = "paused"
                ch.notes = "通过飞书卡片暂缓"
            elif choice == "resume":
                ch.status = "ready"
                ch.notes = "用户已完成登录/验证，等待继续推进"

    db.commit()
    db.refresh(action)

    if trigger_side_effects and project is not None:
        threading.Thread(
            target=_run_post_resolve_hooks,
            args=(project.repo, project.local_path, project.slug, action.kind, action.target_code, choice, choice_label, extra or {}),
            daemon=True,
        ).start()

    return action


def _run_post_resolve_hooks(
    repo: str,
    local_path: str,
    project_slug: str,
    kind: str,
    target_code: str,
    choice: str,
    choice_label: str,
    extra: dict[str, Any],
) -> None:
    try:
        if kind == "merge_pr" and choice == "merge":
            pr_num = str(extra.get("pr_number") or target_code).lstrip("#")
            if not pr_num:
                return
            merged = False
            err_msg = ""
            if settings.github_token.strip():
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
                        err_msg = r.text[:160]
            else:
                res = subprocess.run(
                    ["gh", "pr", "merge", pr_num, "-R", repo, "--squash", "--delete-branch"],
                    capture_output=True,
                    text=True,
                    timeout=45,
                )
                merged = res.returncode == 0
                err_msg = (res.stderr or res.stdout or "gh error")[:160]

            if merged:
                if local_path:
                    subprocess.run(
                        ["git", "-C", local_path, "pull", "--ff-only"],
                        check=False,
                        capture_output=True,
                        text=True,
                        timeout=30,
                    )
                send_reminders(f"[{project_slug}] PR #{pr_num} 已自动合并", "已按审批放行完成 squash merge。")
            else:
                send_reminders(f"[{project_slug}] PR #{pr_num} 合并失败", err_msg)

        elif kind in ("approve_proposal", "approve_growth") and choice not in ("defer", "skip", "reject"):
            prompt = (
                f"Beacon 控制面通知：项目 {project_slug}（仓库 {repo}）的任务 {target_code} 已获批准"
                f"（选择：{choice} / {choice_label}）。请拉取 Beacon 控制面最新状态并立即按规范推进执行。"
            )
            try:
                subprocess.run(
                    ["agentapi", "new-conversation", "--model=pro", "--", prompt],
                    capture_output=True,
                    text=True,
                    timeout=25,
                )
            except FileNotFoundError:
                logger.info("agentapi CLI not present in PATH; skipping auto-spawn")
    except Exception as exc:
        logger.exception("post-resolve hook error: %s", exc)
