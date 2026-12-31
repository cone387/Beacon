from __future__ import annotations

import re
from datetime import datetime, timedelta, timezone
from typing import Any

from sqlalchemy import desc, select
from sqlalchemy.orm import Session

from ..models import (
    ApprovalAction,
    ChannelState,
    FeedbackEntry,
    GrowthExperiment,
    MetricSnapshot,
    Project,
    PublishedPost,
    StrategyMemory,
)
from .product_metrics import extract_metric_value

AGENT_ROLE_META: dict[str, dict[str, str]] = {
    "analyst": {
        "label": "指标与归因分析师",
        "summary": "拉取一手注册/活跃/发帖指标，识别当前漏斗最大卡点并生成诊断信号",
    },
    "strategist": {
        "label": "增长策略与实验官",
        "summary": "裁决到期实验、更新有效打法与避坑记忆库，并设计/变异下一轮高 ROI 增长实验",
    },
    "content": {
        "label": "多策略内容分发",
        "summary": "基于胜出打法与实验策略流派产出差异化内容并推进分发，严守产品资料库",
    },
    "cro": {
        "label": "漏斗工程优化师",
        "summary": "聚焦数据或反馈证明漏水的注册/激活/体验卡点，在独立分支实施验证并提 PR",
    },
    "community": {
        "label": "互动与口碑运营官",
        "summary": "追踪发帖新评论与用户反馈，起草真人感回复并聚类高频痛点驱动产品迭代",
    },
}

MAX_AUTO_AGENT_DISPATCHES_PER_HOUR = 6

METRIC_LABEL_ZH: dict[str, str] = {
    "registered_users": "总注册用户",
    "new_users_24h": "24小时新增注册",
    "new_users_7d": "7日新增注册",
    "dau": "日活",
    "wau": "7日活跃",
    "activated_users": "已激活用户",
    "paid_users": "付费用户",
    "core_actions_7d": "7日核心产出",
    "stars": "GitHub Stars",
    "gh_unique_visitors_14d": "14日独立访客",
}


class RateLimitError(ValueError):
    """自动化派发触发频率上限保护。"""


def format_metric_label(metric_key: str) -> str:
    return METRIC_LABEL_ZH.get((metric_key or "").strip(), metric_key or "核心指标")


def _ensure_utc(dt: datetime | None) -> datetime | None:
    if dt is None:
        return None
    return dt if dt.tzinfo is not None else dt.replace(tzinfo=timezone.utc)


def reap_stale_running_actions(db: Session, timeout_minutes: int = 45) -> int:
    """自动回收超过阈值仍停留在 running 状态的异常中断会话，避免永久卡死派发队列。"""
    now = datetime.now(timezone.utc)
    cutoff = now - timedelta(minutes=max(10, timeout_minutes))
    stale_rows = db.scalars(
        select(ApprovalAction).where(
            ApprovalAction.dispatch_status == "running",
            ApprovalAction.dispatched_at.is_not(None),
            ApprovalAction.dispatched_at < cutoff,
        )
    ).all()
    for row in stale_rows:
        row.dispatch_status = "failed"
        row.completed_at = now
        row.execution_result = f"本机执行会话超过 {timeout_minutes} 分钟未回执，系统已自动标记超时释放队列"
    if stale_rows:
        db.commit()
    return len(stale_rows)


def next_experiment_code(db: Session, project_id: int) -> str:
    codes = db.scalars(select(GrowthExperiment.code).where(GrowthExperiment.project_id == project_id)).all()
    max_num = 0
    for c in codes:
        m = re.match(r"^EXP-(\d+)$", (c or "").strip(), re.IGNORECASE)
        if m:
            max_num = max(max_num, int(m.group(1)))
    return f"EXP-{max_num + 1}"


def latest_snapshot(db: Session, project_id: int) -> MetricSnapshot | None:
    return db.scalar(
        select(MetricSnapshot)
        .where(MetricSnapshot.project_id == project_id)
        .order_by(desc(MetricSnapshot.recorded_at), desc(MetricSnapshot.id))
        .limit(1)
    )


def dispatch_agent_action(
    db: Session,
    project: Project,
    *,
    role: str,
    focus: str = "",
    experiment_code: str = "",
    title: str = "",
    resolved_via: str = "web_ui",
) -> ApprovalAction:
    meta = AGENT_ROLE_META[role]
    now = datetime.now(timezone.utc)
    choice = f"agent:{role}"
    target = experiment_code or role

    # 1. Server-side dedup: reuse existing in-flight action for same (project, role, target)
    in_flight = db.scalar(
        select(ApprovalAction).where(
            ApprovalAction.project_id == project.id,
            ApprovalAction.choice == choice,
            ApprovalAction.target_code == target,
            ApprovalAction.dispatch_status.in_(["queued", "running"]),
        )
    )
    if in_flight is not None:
        return in_flight

    # 2. Server-side anti-loop circuit breaker for automated downstream chains
    if resolved_via != "web_ui":
        one_hour_ago = now - timedelta(hours=1)
        recent_auto = len(
            db.scalars(
                select(ApprovalAction.id).where(
                    ApprovalAction.project_id == project.id,
                    ApprovalAction.choice.like("agent:%"),
                    ApprovalAction.resolved_via != "web_ui",
                    ApprovalAction.created_at >= one_hour_ago,
                )
            ).all()
        )
        if recent_auto >= MAX_AUTO_AGENT_DISPATCHES_PER_HOUR:
            raise RateLimitError(
                f"过去 1 小时内该项目已自动派发 {recent_auto} 次专职 Agent，已触发防循环限流保护"
            )

    suffix = f"-{experiment_code.lower()}" if experiment_code else ""
    action_id = f"{project.slug}-agent-{role}{suffix}-{int(now.timestamp())}"
    if db.scalar(select(ApprovalAction).where(ApprovalAction.action_id == action_id)):
        action_id = f"{action_id}-{now.microsecond}"

    detail_parts = []
    if experiment_code:
        detail_parts.append(f"关联实验：{experiment_code}")
    if focus.strip():
        detail_parts.append(focus.strip())

    action = ApprovalAction(
        action_id=action_id,
        project_id=project.id,
        kind="manual_run",
        target_code=target,
        title=(title.strip() or f"{meta['label']}{f' · {experiment_code}' if experiment_code else ''}")[:240],
        summary=meta["summary"],
        detail="\n".join(detail_parts),
        reference_url=project.homepage_url or (f"https://github.com/{project.repo}" if project.repo else ""),
        buttons=[],
        status="resolved",
        choice=choice,
        choice_label=meta["label"],
        resolved_via=resolved_via,
        resolved_at=now,
        dispatch_status="queued",
        execution_result=f"已派发专职 Agent（{meta['label']}），等待本机 Runner 认领执行（1 分钟内）",
    )
    db.add(action)
    return action


def start_experiment_in_db(
    db: Session,
    project: Project,
    exp: GrowthExperiment,
    *,
    dispatch_agent: bool = True,
    focus: str = "",
    resolved_via: str = "web_ui",
) -> tuple[GrowthExperiment, ApprovalAction | None]:
    if exp.status != "proposed":
        raise ValueError("仅提案中的实验允许启动，当前实验已处于启动或结案状态")

    now = datetime.now(timezone.utc)
    snap = latest_snapshot(db, project.id)
    live_val = extract_metric_value(snap, exp.target_metric)
    if exp.baseline_value == 0.0 and live_val > 0:
        exp.baseline_value = live_val
    if exp.target_value <= exp.baseline_value:
        exp.target_value = exp.baseline_value + 1.0
    exp.status = "running"
    exp.started_at = now
    exp.evaluate_at = now + timedelta(days=max(1, exp.observation_days))
    exp.completed_at = None

    action: ApprovalAction | None = None
    if dispatch_agent:
        metric_name = format_metric_label(exp.target_metric)
        brief = [
            f"执行实验 {exp.code}：{exp.title}",
            f"策略流派：{exp.strategy_tag}",
            f"假设：{exp.hypothesis}",
            f"目标指标：{metric_name}（基线 {exp.baseline_value:g} → 目标 {exp.target_value:g}，观察 {exp.observation_days} 天）",
        ]
        if exp.execution_plan:
            brief.append(f"执行方案：{exp.execution_plan}")
        if focus.strip():
            brief.append(f"补充指令：{focus.strip()}")
        action = dispatch_agent_action(
            db,
            project,
            role=exp.agent_role if exp.agent_role in AGENT_ROLE_META else "content",
            focus="\n".join(brief),
            experiment_code=exp.code,
            title=f"运行实验 {exp.code} · {exp.title}",
            resolved_via=resolved_via,
        )

    db.commit()
    db.refresh(exp)
    if action is not None:
        db.refresh(action)
    return exp, action


def evaluate_experiment_in_db(
    db: Session,
    project: Project,
    exp: GrowthExperiment,
    *,
    verdict: str | None = None,
    actual_value: float | None = None,
    verdict_summary: str = "",
    next_mutation: str = "",
    auto_record_memory: bool = True,
) -> tuple[GrowthExperiment, StrategyMemory | None]:
    if exp.status in ("proposed", "cancelled", "mutated"):
        raise ValueError("当前状态的实验不可裁决，请先启动实验或查看衍生实验")

    now = datetime.now(timezone.utc)
    snap = latest_snapshot(db, project.id)
    if actual_value is None and snap is None:
        raise ValueError("该项目尚未采集任何指标快照，请先采集指标或手动输入实测值后再裁决")

    measured = float(actual_value) if actual_value is not None else extract_metric_value(snap, exp.target_metric)
    exp.actual_value = measured

    if verdict in ("won", "lost", "evaluating"):
        final_status = verdict
    else:
        if exp.target_value > exp.baseline_value:
            final_status = "won" if measured >= exp.target_value else "lost"
        else:
            final_status = "won" if measured > exp.baseline_value else "lost"

    exp.status = final_status
    if final_status in ("won", "lost"):
        exp.completed_at = now

    delta = measured - exp.baseline_value
    metric_name = format_metric_label(exp.target_metric)
    auto_summary = (
        f"{metric_name}从基线 {exp.baseline_value:g} 变化至 {measured:g}"
        f"（变化 {delta:+g}，目标 {exp.target_value:g}）"
    )
    exp.verdict_summary = verdict_summary.strip() or auto_summary
    if next_mutation.strip():
        exp.next_mutation = next_mutation.strip()

    synced_mem: StrategyMemory | None = None
    if auto_record_memory and final_status in ("won", "lost"):
        mem_type = "winning_playbook" if final_status == "won" else "anti_pattern"
        mem_title = (
            f"有效打法 · {exp.title}" if final_status == "won" else f"避坑复盘 · {exp.title}"
        )[:200]
        mem_content = (
            f"实验假设：{exp.hypothesis}\n"
            f"执行方案：{exp.execution_plan or '见实验详情'}\n"
            f"复盘结论：{exp.verdict_summary}"
            + (f"\n下轮变异方向：{exp.next_mutation}" if exp.next_mutation else "")
        )
        existing_mem = db.scalar(
            select(StrategyMemory).where(
                StrategyMemory.project_id == project.id,
                StrategyMemory.source_experiment_code == exp.code,
            )
        )
        if existing_mem is None:
            synced_mem = StrategyMemory(
                project_id=project.id,
                memory_type=mem_type,
                agent_role=exp.agent_role,
                strategy_tag=exp.strategy_tag,
                title=mem_title,
                content=mem_content,
                evidence=auto_summary,
                confidence=4 if final_status == "won" else 3,
                source_experiment_code=exp.code,
                is_active=True,
            )
            db.add(synced_mem)
        else:
            existing_mem.memory_type = mem_type
            existing_mem.title = mem_title
            existing_mem.content = mem_content
            existing_mem.evidence = auto_summary
            existing_mem.confidence = 4 if final_status == "won" else 3
            existing_mem.is_active = True
            synced_mem = existing_mem

    db.commit()
    db.refresh(exp)
    if synced_mem is not None:
        db.refresh(synced_mem)
    return exp, synced_mem


def _is_channel_eligible_now(ch: ChannelState, now: datetime) -> bool:
    if ch.status != "ready":
        return False
    last_dt = _ensure_utc(ch.last_posted_at)
    if last_dt is None:
        return True
    return (last_dt + timedelta(days=ch.cooldown_days)) <= now


def diagnose_bottlenecks(
    snap: MetricSnapshot | None,
    posts: list[PublishedPost],
    open_feedback_count: int,
    running_experiments: list[GrowthExperiment],
    proposed_count: int = 0,
) -> list[dict[str, str]]:
    """基于一手业务指标与近期发帖状态自动诊断当前漏斗最大卡点，供 Analyst & Strategist 决策。"""
    signals: list[dict[str, str]] = []
    if snap is None:
        signals.append(
            {
                "severity": "high",
                "recommended_role": "analyst",
                "signal": "尚未采集任何指标基线，需先运行一次完整采集建立北极星基线。",
            }
        )
        return signals

    now = datetime.now(timezone.utc)
    recent_cutoff = now - timedelta(days=14)
    recent_posts = [p for p in posts if (_ensure_utc(p.published_at) or now) >= recent_cutoff]
    recent_views = sum(p.latest_views for p in recent_posts)

    if not snap.site_ok:
        signals.append(
            {
                "severity": "critical",
                "recommended_role": "cro",
                "signal": "官网或核心链路探活异常，严禁在可用性恢复前继续大规模导流。",
            }
        )
    if snap.registered_users > 0 and snap.activated_users < snap.registered_users * 0.5:
        rate = round(snap.activated_users * 100.0 / snap.registered_users, 1)
        signals.append(
            {
                "severity": "high",
                "recommended_role": "cro",
                "signal": f"注册后激活率偏低（{snap.activated_users}/{snap.registered_users} = {rate}%），优先优化新手首次体验与引导。",
            }
        )
    if snap.registered_users > 0 and snap.wau < max(1, int(snap.registered_users * 0.3)):
        signals.append(
            {
                "severity": "medium",
                "recommended_role": "cro",
                "signal": f"7 日留存活跃偏低（7日活跃 {snap.wau} / 总注册 {snap.registered_users}），需排查回访动机与通知触达。",
            }
        )
    if recent_views >= 200 and snap.new_users_7d == 0:
        signals.append(
            {
                "severity": "high",
                "recommended_role": "cro",
                "signal": f"近 14 天内容累计曝光 {recent_views} 但 7 日新增注册为 0，说明落地页首屏承接或体验门槛过高。",
            }
        )
    if len(recent_posts) == 0 or (recent_views < 50 and snap.new_users_7d == 0):
        signals.append(
            {
                "severity": "high",
                "recommended_role": "content",
                "signal": "近 14 天获客侧曝光与发布量不足，需按差异化策略流派开展小步内容实验破冰。",
            }
        )
    if open_feedback_count > 0:
        signals.append(
            {
                "severity": "medium",
                "recommended_role": "community",
                "signal": f"当前存在 {open_feedback_count} 条待处理反馈，需尽快分诊转化为实验或修复任务。",
            }
        )
    if len(running_experiments) == 0:
        if proposed_count > 0:
            signals.append(
                {
                    "severity": "medium",
                    "recommended_role": "strategist",
                    "signal": f"已有 {proposed_count} 条 AI 规划的策略草案待你审核，可直接微调后批准启动。",
                }
            )
        else:
            signals.append(
                {
                    "severity": "medium",
                    "recommended_role": "strategist",
                    "signal": "当前实验池为空，系统将自动派发策略官规划新一轮待审核实验草案。",
                }
            )
    return signals


def build_agent_context(db: Session, project: Project) -> dict[str, Any]:
    now = datetime.now(timezone.utc)
    snap = latest_snapshot(db, project.id)
    exps = db.scalars(
        select(GrowthExperiment)
        .where(GrowthExperiment.project_id == project.id)
        .order_by(desc(GrowthExperiment.created_at))
        .limit(20)
    ).all()
    memories = db.scalars(
        select(StrategyMemory)
        .where(StrategyMemory.project_id == project.id, StrategyMemory.is_active.is_(True))
        .order_by(desc(StrategyMemory.confidence), desc(StrategyMemory.updated_at))
    ).all()
    posts = db.scalars(
        select(PublishedPost)
        .where(PublishedPost.project_id == project.id)
        .order_by(desc(PublishedPost.published_at))
        .limit(15)
    ).all()
    open_fbs = db.scalars(
        select(FeedbackEntry)
        .where(FeedbackEntry.project_id == project.id, FeedbackEntry.status == "open")
        .order_by(desc(FeedbackEntry.created_at))
        .limit(20)
    ).all()
    channels = db.scalars(select(ChannelState).where(ChannelState.project_id == project.id)).all()

    running_exps = [e for e in exps if e.status in ("running", "evaluating")]
    proposed_count = sum(1 for e in exps if e.status == "proposed")
    bottlenecks = diagnose_bottlenecks(snap, list(posts), len(open_fbs), running_exps, proposed_count=proposed_count)

    return {
        "project": {
            "slug": project.slug,
            "name": project.name,
            "repo": project.repo,
            "homepage_url": project.homepage_url,
            "phase": project.phase,
            "north_star_metric": project.north_star_metric,
            "facts_md": project.facts_md,
        },
        "latest_metrics": (
            {
                "recorded_at": snap.recorded_at.isoformat(),
                "registered_users": snap.registered_users,
                "new_users_24h": snap.new_users_24h,
                "new_users_7d": snap.new_users_7d,
                "dau": snap.dau,
                "wau": snap.wau,
                "activated_users": snap.activated_users,
                "paid_users": snap.paid_users,
                "core_actions_7d": snap.core_actions_7d,
                "stars": snap.stars,
                "site_ok": snap.site_ok,
                "extra_metrics": snap.extra_metrics or {},
            }
            if snap
            else None
        ),
        "bottlenecks": bottlenecks,
        "experiments": [
            {
                "id": e.id,
                "code": e.code,
                "title": e.title,
                "agent_role": e.agent_role,
                "strategy_tag": e.strategy_tag,
                "hypothesis": e.hypothesis,
                "execution_plan": e.execution_plan,
                "target_metric": e.target_metric,
                "baseline_value": e.baseline_value,
                "target_value": e.target_value,
                "actual_value": e.actual_value,
                "live_value": extract_metric_value(snap, e.target_metric),
                "status": e.status,
                "verdict_summary": e.verdict_summary,
                "next_mutation": e.next_mutation,
                "evaluate_at": e.evaluate_at.isoformat() if e.evaluate_at else None,
            }
            for e in exps
        ],
        "winning_playbook": [
            {
                "id": m.id,
                "strategy_tag": m.strategy_tag,
                "title": m.title,
                "content": m.content,
                "evidence": m.evidence,
                "confidence": m.confidence,
            }
            for m in memories
            if m.memory_type == "winning_playbook"
        ],
        "anti_patterns": [
            {
                "id": m.id,
                "strategy_tag": m.strategy_tag,
                "title": m.title,
                "content": m.content,
                "evidence": m.evidence,
            }
            for m in memories
            if m.memory_type == "anti_pattern"
        ],
        "insights": [
            {"id": m.id, "strategy_tag": m.strategy_tag, "title": m.title, "content": m.content}
            for m in memories
            if m.memory_type == "insight"
        ],
        "recent_posts": [
            {
                "id": p.id,
                "channel_key": p.channel_key,
                "title": p.title,
                "post_url": p.post_url,
                "tracking_status": p.tracking_status,
                "published_at": p.published_at.isoformat(),
                "views": p.latest_views,
                "likes": p.latest_likes,
                "comments": p.latest_comments,
                "star_delta_7d": p.star_delta_7d,
            }
            for p in posts[:10]
        ],
        "open_feedback": [
            {
                "id": f.id,
                "category": f.category,
                "source": f.source,
                "content": f.content,
                "source_url": f.source_url,
            }
            for f in open_fbs
        ],
        "ready_channels": [
            {"channel_key": c.channel_key, "label": c.label, "status": c.status, "cooldown_days": c.cooldown_days}
            for c in channels
            if _is_channel_eligible_now(c, now)
        ],
    }
