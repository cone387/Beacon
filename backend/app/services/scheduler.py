from __future__ import annotations

import logging
import threading
from datetime import datetime, timedelta, timezone
from typing import Any

from sqlalchemy import desc, select

from ..config import settings
from ..database import SessionLocal
from ..models import ApprovalAction, GrowthExperiment, MetricSnapshot, Project, PublishedPost
from .collector import collect_project_metrics, sync_project_prs_in_db
from .experiment_engine import (
    RateLimitError,
    dispatch_agent_action,
    format_metric_label,
    latest_snapshot,
    reap_stale_running_actions,
)
from .post_collector import (
    collect_post_metrics_from_web,
    is_post_due_for_check,
    record_post_snapshot_in_db,
    supports_auto_collect,
)
from .product_metrics import backfill_user_deltas, extract_metric_value

logger = logging.getLogger("beacon.scheduler")

MAX_AUTO_EVAL_DISPATCHES_PER_EXPERIMENT = 2
EVAL_RETRY_COOLDOWN_HOURS = 6
AUTO_PLAN_COOLDOWN_HOURS = 24


class BeaconScheduler:
    """轻量后台定时调度器：自动采一手产品与开源指标、同步 PR、按黄金窗口回采发帖、回收超时任务并触发到期实验评估。"""

    def __init__(self) -> None:
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None
        self.running: bool = False
        self.last_metric_run_at: datetime | None = None
        self.last_post_run_at: datetime | None = None
        self.last_experiment_eval_at: datetime | None = None
        self.last_error: str = ""

    def start_background(self) -> None:
        if not settings.beacon_auto_collect_enabled:
            logger.info("BeaconScheduler disabled by BEACON_AUTO_COLLECT_ENABLED=false")
            return
        if self._thread is not None and self._thread.is_alive():
            return
        self._stop.clear()
        self._thread = threading.Thread(target=self._loop, name="beacon-scheduler", daemon=True)
        self._thread.start()
        self.running = True
        logger.info(
            "BeaconScheduler started (metrics=%dm, posts=%dm, experiments=%dm)",
            settings.beacon_metric_interval_minutes,
            settings.beacon_post_check_interval_minutes,
            settings.beacon_experiment_eval_interval_minutes,
        )

    def stop(self) -> None:
        self._stop.set()
        self.running = False

    def status_dict(self) -> dict[str, Any]:
        return {
            "enabled": bool(settings.beacon_auto_collect_enabled),
            "running": self.running,
            "metric_interval_minutes": settings.beacon_metric_interval_minutes,
            "post_check_interval_minutes": settings.beacon_post_check_interval_minutes,
            "experiment_eval_interval_minutes": settings.beacon_experiment_eval_interval_minutes,
            "last_metric_run_at": self.last_metric_run_at.isoformat() if self.last_metric_run_at else None,
            "last_post_run_at": self.last_post_run_at.isoformat() if self.last_post_run_at else None,
            "last_experiment_eval_at": self.last_experiment_eval_at.isoformat() if self.last_experiment_eval_at else None,
            "last_error": self.last_error,
        }

    def _loop(self) -> None:
        if self._stop.wait(45):
            return

        while not self._stop.is_set():
            now = datetime.now(timezone.utc)
            try:
                self.run_stale_action_reap()

                metric_interval = timedelta(minutes=max(15, settings.beacon_metric_interval_minutes))
                if self.last_metric_run_at is None or (now - self.last_metric_run_at) >= metric_interval:
                    self.run_project_metrics_tick()
                    self.last_metric_run_at = datetime.now(timezone.utc)

                post_interval = timedelta(minutes=max(10, settings.beacon_post_check_interval_minutes))
                if self.last_post_run_at is None or (now - self.last_post_run_at) >= post_interval:
                    self.run_post_tracking_tick()
                    self.last_post_run_at = datetime.now(timezone.utc)

                eval_interval = timedelta(minutes=max(15, settings.beacon_experiment_eval_interval_minutes))
                if self.last_experiment_eval_at is None or (now - self.last_experiment_eval_at) >= eval_interval:
                    self.run_experiment_eval_tick()
                    self.run_auto_plan_tick()
                    self.last_experiment_eval_at = datetime.now(timezone.utc)

                self.last_error = ""
            except Exception as exc:
                logger.exception("BeaconScheduler tick error: %s", exc)
                self.last_error = type(exc).__name__

            if self._stop.wait(300):
                break

    def run_stale_action_reap(self) -> int:
        db = SessionLocal()
        try:
            return reap_stale_running_actions(db, timeout_minutes=45)
        finally:
            db.close()

    def run_project_metrics_tick(self) -> int:
        db = SessionLocal()
        collected = 0
        try:
            projects = db.scalars(select(Project).where(Project.is_active.is_(True))).all()
            for proj in projects:
                cfg = proj.tracking_config or {}
                if cfg.get("auto_collect_enabled") is False:
                    continue
                try:
                    prev = latest_snapshot(db, proj.id)
                    data = collect_project_metrics(
                        proj.repo,
                        proj.homepage_url,
                        cfg,
                        slug=proj.slug,
                        previous_snapshot=prev,
                    )
                    exact_24h = bool(data.pop("_exact_24h", False))
                    exact_7d = bool(data.pop("_exact_7d", False))
                    backfill_user_deltas(db, proj.id, data, exact_24h=exact_24h, exact_7d=exact_7d)
                    db.add(MetricSnapshot(project_id=proj.id, **data))
                    sync_project_prs_in_db(db, proj)
                    db.commit()
                    collected += 1
                except Exception as exc:
                    logger.warning("Scheduled collect failed for %s: %s", proj.slug, exc)
                    db.rollback()
        finally:
            db.close()
        return collected

    def run_post_tracking_tick(self) -> int:
        db = SessionLocal()
        checked = 0
        now = datetime.now(timezone.utc)
        try:
            posts = db.scalars(select(PublishedPost).where(PublishedPost.tracking_status == "active")).all()
            for post in posts:
                if not is_post_due_for_check(post, now):
                    continue
                if not supports_auto_collect(post.post_url):
                    until = post.tracking_until
                    if until is not None:
                        until_utc = until if until.tzinfo else until.replace(tzinfo=timezone.utc)
                        if now >= until_utc:
                            post.tracking_status = "archived"
                            db.commit()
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
                    checked += 1
        finally:
            db.close()
        return checked

    def run_experiment_eval_tick(self) -> int:
        """检查到达观察窗口的运行中实验，自动拉取实测值标记 evaluating，并幂等派发 Strategist Agent 复盘裁决。"""
        db = SessionLocal()
        triggered = 0
        now = datetime.now(timezone.utc)
        try:
            exps = db.scalars(
                select(GrowthExperiment).where(GrowthExperiment.status.in_(["running", "evaluating"]))
            ).all()
            for exp in exps:
                if exp.evaluate_at is None:
                    continue
                eval_utc = exp.evaluate_at if exp.evaluate_at.tzinfo else exp.evaluate_at.replace(tzinfo=timezone.utc)
                if now < eval_utc:
                    continue
                try:
                    proj = db.get(Project, exp.project_id)
                    if proj is None or not proj.is_active:
                        continue
                    snap = latest_snapshot(db, proj.id)
                    if snap is None:
                        continue
                    exp.actual_value = extract_metric_value(snap, exp.target_metric)
                    exp.status = "evaluating"

                    has_inflight = db.scalar(
                        select(ApprovalAction.id).where(
                            ApprovalAction.project_id == proj.id,
                            ApprovalAction.target_code == exp.code,
                            ApprovalAction.choice == "agent:strategist",
                            ApprovalAction.dispatch_status.in_(["queued", "running"]),
                        )
                    )
                    if has_inflight is None:
                        past_eval_dispatches = db.scalars(
                            select(ApprovalAction)
                            .where(
                                ApprovalAction.project_id == proj.id,
                                ApprovalAction.target_code == exp.code,
                                ApprovalAction.choice == "agent:strategist",
                                ApprovalAction.resolved_via == "scheduler",
                            )
                            .order_by(desc(ApprovalAction.created_at), desc(ApprovalAction.id))
                        ).all()

                        should_dispatch = True
                        if len(past_eval_dispatches) >= MAX_AUTO_EVAL_DISPATCHES_PER_EXPERIMENT:
                            logger.warning(
                                "Experiment %s reached max auto-eval dispatches (%d); waiting for manual verdict",
                                exp.code,
                                MAX_AUTO_EVAL_DISPATCHES_PER_EXPERIMENT,
                            )
                            should_dispatch = False
                        elif past_eval_dispatches:
                            last_ts = past_eval_dispatches[0].completed_at or past_eval_dispatches[0].created_at
                            if last_ts is not None:
                                last_utc = last_ts if last_ts.tzinfo else last_ts.replace(tzinfo=timezone.utc)
                                if (now - last_utc) < timedelta(hours=EVAL_RETRY_COOLDOWN_HOURS):
                                    should_dispatch = False

                        if should_dispatch:
                            metric_name = format_metric_label(exp.target_metric)
                            focus = (
                                f"实验 {exp.code}（{exp.title}）已到达 {exp.observation_days} 天观察窗口。\n"
                                f"目标指标 {metric_name}：基线 {exp.baseline_value:g} → 实测 {exp.actual_value:g}（目标 {exp.target_value:g}）。\n"
                                "请先刷新一次 /collect，再结合最新指标与帖子/反馈数据完成裁决，沉淀有效打法或避坑教训，并立项下一轮放大或变异实验。"
                            )
                            try:
                                dispatch_agent_action(
                                    db,
                                    proj,
                                    role="strategist",
                                    focus=focus,
                                    experiment_code=exp.code,
                                    title=f"到期裁决 {exp.code} · {exp.title}",
                                    resolved_via="scheduler",
                                )
                                triggered += 1
                            except RateLimitError as rate_exc:
                                logger.warning("Skipped auto-dispatch strategist for %s: %s", exp.code, rate_exc)
                    db.commit()
                except Exception as exc:
                    logger.warning("Experiment eval tick failed for %s: %s", exp.code, exc)
                    db.rollback()
        finally:
            db.close()
        return triggered

    def run_auto_plan_tick(self) -> int:
        """空池自动规划：若活跃项目既无进行中实验、也无待审核草案，自动派发 Strategist 规划 2~3 条待审核实验草案（24h 冷却防刷屏）。"""
        db = SessionLocal()
        triggered = 0
        now = datetime.now(timezone.utc)
        cooldown_cutoff = now - timedelta(hours=AUTO_PLAN_COOLDOWN_HOURS)
        try:
            projects = db.scalars(select(Project).where(Project.is_active.is_(True))).all()
            for proj in projects:
                try:
                    has_open_exp = db.scalar(
                        select(GrowthExperiment.id).where(
                            GrowthExperiment.project_id == proj.id,
                            GrowthExperiment.status.in_(["proposed", "running", "evaluating"]),
                        )
                    )
                    if has_open_exp is not None:
                        continue

                    has_inflight = db.scalar(
                        select(ApprovalAction.id).where(
                            ApprovalAction.project_id == proj.id,
                            ApprovalAction.choice == "agent:strategist",
                            ApprovalAction.dispatch_status.in_(["queued", "running"]),
                        )
                    )
                    if has_inflight is not None:
                        continue

                    recent_auto_plan = db.scalar(
                        select(ApprovalAction.id).where(
                            ApprovalAction.project_id == proj.id,
                            ApprovalAction.choice == "agent:strategist",
                            ApprovalAction.target_code == "AUTO-PLAN",
                            ApprovalAction.resolved_via == "scheduler",
                            ApprovalAction.created_at >= cooldown_cutoff,
                        )
                    )
                    if recent_auto_plan is not None:
                        continue

                    focus = (
                        f"项目 {proj.name} 当前实验池为空（无运行中实验、无待审核草案）。\n"
                        "请先调用 /collect 与 GET /agent-context 结合最新一手业务指标、facts.md、有效打法与避坑库，\n"
                        "自动规划 2~3 条差异化增长实验草案（务必设 start_now=false, dispatch_agent=false 留作待用户审核修改状态），\n"
                        "涵盖不同策略流派（如内容差异化切口 + 漏斗转化优化），不要私自启动，规划完成后汇报给用户审核放行。"
                    )
                    try:
                        dispatch_agent_action(
                            db,
                            proj,
                            role="strategist",
                            focus=focus,
                            experiment_code="AUTO-PLAN",
                            title=f"自动规划新一轮增长实验草案 · {proj.name}",
                            resolved_via="scheduler",
                        )
                        triggered += 1
                    except RateLimitError as rate_exc:
                        logger.warning("Skipped auto-plan strategist for %s: %s", proj.slug, rate_exc)
                    db.commit()
                except Exception as exc:
                    logger.warning("Auto-plan tick failed for %s: %s", proj.slug, exc)
                    db.rollback()
        finally:
            db.close()
        return triggered


beacon_scheduler = BeaconScheduler()
