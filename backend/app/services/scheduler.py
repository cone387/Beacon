from __future__ import annotations

import logging
import threading
from datetime import datetime, timedelta, timezone
from typing import Any

from sqlalchemy import select

from ..config import settings
from ..database import SessionLocal
from ..models import MetricSnapshot, Project, PublishedPost
from .collector import collect_project_metrics, sync_project_prs_in_db
from .post_collector import (
    collect_post_metrics_from_web,
    is_post_due_for_check,
    record_post_snapshot_in_db,
    supports_auto_collect,
)

logger = logging.getLogger("beacon.scheduler")


class BeaconScheduler:
    """轻量后台定时调度器：自动采集项目多维指标、同步 PR 状态，并按黄金衰变曲线回采发帖数据。"""

    def __init__(self) -> None:
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None
        self.running: bool = False
        self.last_metric_run_at: datetime | None = None
        self.last_post_run_at: datetime | None = None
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
            "BeaconScheduler started (metrics=%dm, posts=%dm)",
            settings.beacon_metric_interval_minutes,
            settings.beacon_post_check_interval_minutes,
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
            "last_metric_run_at": self.last_metric_run_at.isoformat() if self.last_metric_run_at else None,
            "last_post_run_at": self.last_post_run_at.isoformat() if self.last_post_run_at else None,
            "last_error": self.last_error,
        }

    def _loop(self) -> None:
        # Initial grace period so startup stays instant and tests aren't disturbed.
        if self._stop.wait(45):
            return

        while not self._stop.is_set():
            now = datetime.now(timezone.utc)
            try:
                metric_interval = timedelta(minutes=max(15, settings.beacon_metric_interval_minutes))
                if self.last_metric_run_at is None or (now - self.last_metric_run_at) >= metric_interval:
                    self.run_project_metrics_tick()
                    self.last_metric_run_at = datetime.now(timezone.utc)

                post_interval = timedelta(minutes=max(10, settings.beacon_post_check_interval_minutes))
                if self.last_post_run_at is None or (now - self.last_post_run_at) >= post_interval:
                    self.run_post_tracking_tick()
                    self.last_post_run_at = datetime.now(timezone.utc)

                self.last_error = ""
            except Exception as exc:
                logger.exception("BeaconScheduler tick error: %s", exc)
                self.last_error = str(exc)[:200]

            if self._stop.wait(300):
                break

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
                    data = collect_project_metrics(proj.repo, proj.homepage_url, cfg)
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
                    # Even for manual/logged-in platforms, still auto-archive once tracking_until passes.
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


beacon_scheduler = BeaconScheduler()
