from __future__ import annotations

import logging
import time
from datetime import datetime, timedelta, timezone
from typing import Any
from urllib.parse import urlparse

import httpx
import psycopg
from sqlalchemy import asc, desc, select
from sqlalchemy.orm import Session

from ..config import settings
from ..models import MetricSnapshot

logger = logging.getLogger("beacon.product_metrics")

FIRST_CLASS_METRIC_KEYS = (
    "registered_users",
    "new_users_24h",
    "new_users_7d",
    "dau",
    "wau",
    "activated_users",
    "paid_users",
    "core_actions_7d",
)

PG_READONLY_OPTIONS = "-c default_transaction_read_only=on -c statement_timeout=5000"


def _normalize_pg_dsn(url: str) -> str:
    dsn = url.strip()
    if dsn.startswith("postgresql+psycopg://"):
        return "postgresql://" + dsn[len("postgresql+psycopg://") :]
    return dsn


def _collect_simmer_pg(dsn: str) -> dict[str, Any]:
    """只读聚合查询 Simmer 生产库核心产品指标（零 PII，严禁查邮箱/凭据/用户原文）。"""
    out: dict[str, Any] = {k: 0 for k in FIRST_CLASS_METRIC_KEYS}
    extra: dict[str, Any] = {"product_adapter": "simmer_pg"}
    with psycopg.connect(_normalize_pg_dsn(dsn), connect_timeout=5, options=PG_READONLY_OPTIONS) as conn:
        with conn.cursor() as cur:
            cur.execute("SELECT count(*)::int FROM simmer.workspaces")
            ws_total = int((cur.fetchone() or [0])[0] or 0)

            cur.execute(
                "SELECT count(DISTINCT workspace_id)::int FROM simmer.workspace_members WHERE role = 'member'"
            )
            member_ws = int((cur.fetchone() or [0])[0] or 0)

            pro_ws = 0
            try:
                cur.execute(
                    """SELECT count(*)::int FROM simmer.model_providers
                       WHERE id = '__billing__' AND model IN ('pro', 'enterprise')"""
                )
                pro_ws = int((cur.fetchone() or [0])[0] or 0)
            except Exception:
                conn.rollback()

            cur.execute(
                """SELECT coalesce(state->>'status', 'waiting') AS status,
                          CASE WHEN jsonb_typeof(state->'artifacts') = 'array'
                               THEN jsonb_array_length(state->'artifacts')::int
                               ELSE 0 END AS art_cnt,
                          CASE WHEN jsonb_typeof(state->'artifacts') = 'array'
                               THEN (SELECT count(*)::int FROM jsonb_array_elements(state->'artifacts') a
                                     WHERE a->>'status' = 'accepted')
                               ELSE 0 END AS acc_cnt,
                          CASE WHEN jsonb_typeof(state->'artifacts') = 'array'
                               THEN (SELECT count(*)::int FROM jsonb_array_elements(state->'artifacts') a
                                     WHERE a->>'status' = 'rejected')
                               ELSE 0 END AS rej_cnt,
                          workspace_id::text,
                          coalesce((state->>'updated')::float, 0) AS updated
                   FROM simmer.pipeline_state
                   WHERE state->>'schema' = '2'"""
            )
            rows = cur.fetchall()

            now_ts = time.time()
            cutoff_1d = now_ts - 86400
            cutoff_7d = now_ts - 7 * 86400
            active_lines = 0
            total_artifacts = 0
            accepted = 0
            rejected = 0
            activated_ws: set[str] = set()
            dau_ws: set[str] = set()
            wau_ws: set[str] = set()
            for status, art_cnt, acc_cnt, rej_cnt, wid_s, updated in rows:
                activated_ws.add(wid_s)
                if status != "stopped":
                    active_lines += 1
                total_artifacts += int(art_cnt or 0)
                accepted += int(acc_cnt or 0)
                rejected += int(rej_cnt or 0)
                u_ts = float(updated or 0)
                if u_ts >= cutoff_1d:
                    dau_ws.add(wid_s)
                if u_ts >= cutoff_7d:
                    wau_ws.add(wid_s)

            hosted_7d = 0
            byok_total = 0
            dau_from_inv = 0
            wau_from_inv = 0
            try:
                cur.execute(
                    """SELECT
                         count(*) FILTER (WHERE status='settled' AND pool='new-api' AND COALESCE(result->>'hosted','true')<>'false' AND settled >= now() - interval '7 days')::int,
                         count(*) FILTER (WHERE status='settled' AND pool='new-api' AND COALESCE(result->>'hosted','true')='false')::int,
                         count(DISTINCT workspace_id) FILTER (WHERE settled >= now() - interval '24 hours')::int,
                         count(DISTINCT workspace_id) FILTER (WHERE settled >= now() - interval '7 days')::int
                       FROM simmer.invocations"""
                )
                inv = cur.fetchone()
                if inv:
                    hosted_7d = int(inv[0] or 0)
                    byok_total = int(inv[1] or 0)
                    dau_from_inv = int(inv[2] or 0)
                    wau_from_inv = int(inv[3] or 0)
            except Exception:
                conn.rollback()

            redeemed_total = 0
            active_shares = 0
            try:
                cur.execute("SELECT to_regclass('simmer.redeemed_codes') IS NOT NULL")
                if (cur.fetchone() or [False])[0]:
                    cur.execute("SELECT count(*)::int FROM simmer.redeemed_codes")
                    redeemed_total = int((cur.fetchone() or [0])[0] or 0)
                cur.execute("SELECT to_regclass('simmer.shared_artifacts') IS NOT NULL")
                if (cur.fetchone() or [False])[0]:
                    cur.execute("SELECT count(*)::int FROM simmer.shared_artifacts WHERE revoked_at IS NULL")
                    active_shares = int((cur.fetchone() or [0])[0] or 0)
            except Exception:
                conn.rollback()

    reviewed = accepted + rejected
    out["registered_users"] = ws_total
    out["dau"] = max(len(dau_ws), dau_from_inv)
    out["wau"] = max(len(wau_ws), wau_from_inv)
    out["activated_users"] = len(activated_ws)
    out["paid_users"] = max(pro_ws, redeemed_total)
    out["core_actions_7d"] = hosted_7d if hosted_7d > 0 else total_artifacts

    extra.update(
        {
            "biz_注册工作空间": ws_total,
            "biz_普通成员空间": member_ws,
            "biz_活跃产线": active_lines,
            "biz_累计产物": total_artifacts,
            "biz_7日调用": hosted_7d,
            "biz_BYOK调用": byok_total,
            "biz_有效分享页": active_shares,
            "biz_兑换码使用": redeemed_total,
        }
    )
    if reviewed > 0:
        extra["biz_产物采纳率"] = f"{round(accepted * 100.0 / reviewed, 1)}%"
    out["extra_metrics"] = extra
    out["_exact_24h"] = False
    out["_exact_7d"] = False
    out["_product_adapter_failed"] = False
    return out


def _collect_bbtalk_pg(dsn: str) -> dict[str, Any]:
    """只读聚合查询 BBTalk 生产库核心用户与活跃指标（零 PII，绝不访问凭据/内容明文）。"""
    out: dict[str, Any] = {k: 0 for k in FIRST_CLASS_METRIC_KEYS}
    extra: dict[str, Any] = {"product_adapter": "bbtalk_pg"}
    with psycopg.connect(_normalize_pg_dsn(dsn), connect_timeout=5, options=PG_READONLY_OPTIONS) as conn:
        with conn.cursor() as cur:
            cur.execute("SELECT count(*)::int FROM cb_users WHERE is_active = TRUE")
            registered = int((cur.fetchone() or [0])[0] or 0)

            cur.execute("SELECT count(*)::int FROM cb_users WHERE create_time >= now() - interval '24 hours'")
            new_24h = int((cur.fetchone() or [0])[0] or 0)

            cur.execute("SELECT count(*)::int FROM cb_users WHERE create_time >= now() - interval '7 days'")
            new_7d = int((cur.fetchone() or [0])[0] or 0)

            cur.execute(
                """SELECT count(DISTINCT uid)::int FROM (
                     SELECT id AS uid FROM cb_users WHERE last_login >= now() - interval '24 hours'
                     UNION
                     SELECT user_id AS uid FROM cb_bbtalks WHERE create_time >= now() - interval '24 hours'
                   ) t"""
            )
            dau = int((cur.fetchone() or [0])[0] or 0)

            cur.execute(
                """SELECT count(DISTINCT uid)::int FROM (
                     SELECT id AS uid FROM cb_users WHERE last_login >= now() - interval '7 days'
                     UNION
                     SELECT user_id AS uid FROM cb_bbtalks WHERE create_time >= now() - interval '7 days'
                   ) t"""
            )
            wau = int((cur.fetchone() or [0])[0] or 0)

            cur.execute("SELECT count(DISTINCT user_id)::int FROM cb_bbtalks")
            activated = int((cur.fetchone() or [0])[0] or 0)

            cur.execute("SELECT count(*)::int FROM cb_bbtalks")
            records_total = int((cur.fetchone() or [0])[0] or 0)

            cur.execute("SELECT count(*)::int FROM cb_bbtalks WHERE create_time >= now() - interval '7 days'")
            records_7d = int((cur.fetchone() or [0])[0] or 0)

            cur.execute("SELECT count(*)::int FROM cb_bbtalks WHERE create_time >= now() - interval '24 hours'")
            records_24h = int((cur.fetchone() or [0])[0] or 0)

    out["registered_users"] = registered
    out["new_users_24h"] = new_24h
    out["new_users_7d"] = new_7d
    out["dau"] = dau
    out["wau"] = wau
    out["activated_users"] = activated
    out["paid_users"] = 0
    out["core_actions_7d"] = records_7d

    extra.update(
        {
            "biz_累计碎碎念": records_total,
            "biz_24h记录数": records_24h,
            "biz_7日记录数": records_7d,
        }
    )
    if registered > 0:
        extra["biz_用户激活率"] = f"{round(activated * 100.0 / registered, 1)}%"
    out["extra_metrics"] = extra
    out["_exact_24h"] = True
    out["_exact_7d"] = True
    out["_product_adapter_failed"] = False
    return out


def _collect_http_custom(url: str) -> dict[str, Any]:
    parsed = urlparse(url)
    if parsed.scheme not in ("http", "https") or not parsed.netloc:
        return {"_product_adapter_failed": True, "extra_metrics": {"custom_metrics_error": "invalid_url"}}
    out: dict[str, Any] = {k: 0 for k in FIRST_CLASS_METRIC_KEYS}
    extra: dict[str, Any] = {}
    with httpx.Client(timeout=8.0, follow_redirects=False) as client:
        r = client.get(url)
        if r.status_code != 200:
            return {"_product_adapter_failed": True, "extra_metrics": {"custom_metrics_error": f"http_{r.status_code}"}}
        payload = r.json()
        if not isinstance(payload, dict):
            return {"_product_adapter_failed": True, "extra_metrics": {"custom_metrics_error": "invalid_json"}}

    key_aliases = {
        "registered_users": ("registered_users", "users_total", "workspaces_total", "signups_total"),
        "new_users_24h": ("new_users_24h", "signups_24h"),
        "new_users_7d": ("new_users_7d", "signups_7d"),
        "dau": ("dau", "active_users_1d"),
        "wau": ("wau", "active_users_7d", "active_workspaces_7d"),
        "activated_users": ("activated_users",),
        "paid_users": ("paid_users", "pro_workspaces", "redeemed_codes_total"),
        "core_actions_7d": ("core_actions_7d", "hosted_calls_7d", "records_7d"),
    }
    exact_24h = False
    exact_7d = False
    for target_k, aliases in key_aliases.items():
        for a in aliases:
            val = payload.get(a)
            if isinstance(val, (int, float)) and not isinstance(val, bool):
                out[target_k] = max(0, int(val))
                if target_k == "new_users_24h":
                    exact_24h = True
                elif target_k == "new_users_7d":
                    exact_7d = True
                break

    count = 0
    for k, v in payload.items():
        if count >= 20:
            break
        if isinstance(v, (int, float, str, bool)) and k not in FIRST_CLASS_METRIC_KEYS:
            safe_k = str(k)[:40]
            extra[f"biz_{safe_k}"] = v[:64] if isinstance(v, str) else v
            count += 1
    out["extra_metrics"] = extra
    out["_exact_24h"] = exact_24h
    out["_exact_7d"] = exact_7d
    out["_product_adapter_failed"] = False
    return out


def collect_first_party_product_metrics(slug: str, tracking_config: dict[str, Any] | None = None) -> dict[str, Any]:
    """拉取项目自身的一手用户/注册/活跃/付费指标（优先只读直连 Postgres 适配器，其次自定义 HTTP JSON）。"""
    cfg = tracking_config or {}
    adapter = str(cfg.get("product_adapter") or "").strip().lower()
    dsn = settings.resolved_product_db_url(slug)

    result: dict[str, Any] = {"_exact_24h": False, "_exact_7d": False, "_product_adapter_failed": False}
    if adapter in ("simmer_pg", "bbtalk_pg"):
        if not dsn:
            result = {
                "_exact_24h": False,
                "_exact_7d": False,
                "_product_adapter_failed": True,
                "extra_metrics": {"product_adapter_error": f"{adapter}:dsn_missing"},
            }
        else:
            try:
                result = _collect_simmer_pg(dsn) if adapter == "simmer_pg" else _collect_bbtalk_pg(dsn)
            except Exception as exc:
                logger.warning("%s collect failed for %s: %s", adapter, slug, type(exc).__name__)
                result = {
                    "_exact_24h": False,
                    "_exact_7d": False,
                    "_product_adapter_failed": True,
                    "extra_metrics": {"product_adapter_error": f"{adapter}:{type(exc).__name__}"},
                }

    custom_url = str(cfg.get("custom_metrics_url") or "").strip()
    if custom_url:
        try:
            http_res = _collect_http_custom(custom_url)
            merged_extra = {**(result.get("extra_metrics") or {}), **(http_res.get("extra_metrics") or {})}
            if http_res.get("_product_adapter_failed"):
                if not adapter:
                    result["_product_adapter_failed"] = True
            else:
                populated_from_http = False
                for k in FIRST_CLASS_METRIC_KEYS:
                    if not result.get(k) and http_res.get(k):
                        result[k] = http_res[k]
                        populated_from_http = True
                if result.get("_product_adapter_failed") and populated_from_http:
                    result["_product_adapter_failed"] = False
                if http_res.get("_exact_24h"):
                    result["_exact_24h"] = True
                if http_res.get("_exact_7d"):
                    result["_exact_7d"] = True
            result["extra_metrics"] = merged_extra
        except Exception as exc:
            logger.debug("custom metrics fetch failed for %s: %s", slug, type(exc).__name__)
            if not adapter:
                result["_product_adapter_failed"] = True
            merged_extra = {**(result.get("extra_metrics") or {}), "custom_metrics_error": type(exc).__name__}
            result["extra_metrics"] = merged_extra

    return result


def backfill_user_deltas(
    db: Session,
    project_id: int,
    data: dict[str, Any],
    *,
    exact_24h: bool = False,
    exact_7d: bool = False,
) -> None:
    """若适配器未提供精确 24h/7d 新增注册（如无注册时间戳的表），则基于 Beacon 历史快照自动补算增量。"""
    reg = int(data.get("registered_users") or 0)
    if reg <= 0:
        return
    now = datetime.now(timezone.utc)

    windows = []
    if not exact_24h:
        windows.append(("new_users_24h", timedelta(hours=24)))
    if not exact_7d:
        windows.append(("new_users_7d", timedelta(days=7)))

    for key, delta_window in windows:
        cutoff = now - delta_window
        anchor = db.scalar(
            select(MetricSnapshot)
            .where(
                MetricSnapshot.project_id == project_id,
                MetricSnapshot.registered_users > 0,
                MetricSnapshot.recorded_at <= cutoff,
            )
            .order_by(desc(MetricSnapshot.recorded_at), desc(MetricSnapshot.id))
            .limit(1)
        )
        if anchor is None:
            anchor = db.scalar(
                select(MetricSnapshot)
                .where(
                    MetricSnapshot.project_id == project_id,
                    MetricSnapshot.registered_users > 0,
                )
                .order_by(asc(MetricSnapshot.recorded_at), asc(MetricSnapshot.id))
                .limit(1)
            )
        if anchor is not None:
            data[key] = max(0, reg - int(anchor.registered_users))


def extract_metric_value(snap: MetricSnapshot | None, metric_key: str) -> float:
    """从 MetricSnapshot 中统一提取任意目标指标数值，用于增长实验自动基线记录与到期裁决。"""
    if snap is None:
        return 0.0
    key = (metric_key or "registered_users").strip()
    direct_fields = {
        "registered_users": snap.registered_users,
        "new_users_24h": snap.new_users_24h,
        "new_users_7d": snap.new_users_7d,
        "dau": snap.dau,
        "wau": snap.wau,
        "activated_users": snap.activated_users,
        "paid_users": snap.paid_users,
        "core_actions_7d": snap.core_actions_7d,
        "stars": snap.stars,
        "forks": snap.forks,
        "open_issues": snap.open_issues,
        "open_prs": snap.open_prs,
    }
    if key in direct_fields:
        return float(direct_fields[key] or 0)
    extra = snap.extra_metrics or {}
    raw = extra.get(key)
    if isinstance(raw, (int, float)):
        return float(raw)
    return 0.0
