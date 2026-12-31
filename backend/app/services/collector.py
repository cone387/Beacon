from __future__ import annotations

import json
import logging
import re
import socket
import ssl
import subprocess
import time
from datetime import datetime, timezone
from typing import Any
from urllib.parse import urlparse

import httpx
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..config import settings
from ..models import MetricSnapshot, Project, TaskItem
from .product_metrics import FIRST_CLASS_METRIC_KEYS, collect_first_party_product_metrics

logger = logging.getLogger("beacon.collector")

PR_URL_RE = re.compile(r"github\.com/([^/]+/[^/]+)/pull/(\d+)", re.IGNORECASE)


def _gh_headers() -> dict[str, str]:
    headers = {"Accept": "application/vnd.github+json", "User-Agent": "Beacon-ControlPlane"}
    if settings.github_token.strip():
        headers["Authorization"] = f"Bearer {settings.github_token.strip()}"
    return headers


def _gh_json(args: list[str]) -> Any:
    proc = subprocess.run(["gh", *args], capture_output=True, text=True, timeout=20)
    if proc.returncode != 0:
        raise RuntimeError(proc.stderr.strip() or proc.stdout.strip() or "gh cli failed")
    return json.loads(proc.stdout)


def _check_ssl_days_left(url: str) -> int | None:
    try:
        parsed = urlparse(url)
        if parsed.scheme != "https" or not parsed.hostname:
            return None
        port = parsed.port or 443
        ctx = ssl.create_default_context()
        with socket.create_connection((parsed.hostname, port), timeout=6) as sock:
            with ctx.wrap_socket(sock, server_hostname=parsed.hostname) as ssock:
                cert = ssock.getpeercert()
        if not cert or "notAfter" not in cert:
            return None
        expires = datetime.strptime(cert["notAfter"], "%b %d %H:%M:%S %Y %Z").replace(tzinfo=timezone.utc)
        delta = expires - datetime.now(timezone.utc)
        return max(0, int(delta.total_seconds() // 86400))
    except Exception:
        return None


def _collect_github_extra(client: httpx.Client, repo: str, headers: dict[str, str]) -> dict[str, Any]:
    extra: dict[str, Any] = {}
    if not repo or "/" not in repo:
        return extra

    # Traffic API requires push permission on token; silently skip on 403/404.
    if "Authorization" in headers:
        try:
            vr = client.get(f"https://api.github.com/repos/{repo}/traffic/views", headers=headers)
            if vr.status_code == 200:
                vd = vr.json()
                extra["gh_views_14d"] = int(vd.get("count") or 0)
                extra["gh_unique_visitors_14d"] = int(vd.get("uniques") or 0)
        except Exception:
            pass
        try:
            cr = client.get(f"https://api.github.com/repos/{repo}/traffic/clones", headers=headers)
            if cr.status_code == 200:
                cd = cr.json()
                extra["gh_clones_14d"] = int(cd.get("count") or 0)
                extra["gh_unique_cloners_14d"] = int(cd.get("uniques") or 0)
        except Exception:
            pass
        try:
            rr = client.get(f"https://api.github.com/repos/{repo}/traffic/popular/referrers", headers=headers)
            if rr.status_code == 200 and isinstance(rr.json(), list):
                extra["gh_top_referrers"] = [
                    {
                        "referrer": str(item.get("referrer") or ""),
                        "count": int(item.get("count") or 0),
                        "uniques": int(item.get("uniques") or 0),
                    }
                    for item in rr.json()[:5]
                ]
        except Exception:
            pass

    # Releases & asset downloads
    try:
        rel_r = client.get(f"https://api.github.com/repos/{repo}/releases?per_page=10", headers=headers)
        if rel_r.status_code == 200 and isinstance(rel_r.json(), list):
            rels = rel_r.json()
            if rels:
                extra["latest_release_tag"] = str(rels[0].get("tag_name") or "")
                downloads = 0
                for rel in rels:
                    for asset in rel.get("assets") or []:
                        downloads += int(asset.get("download_count") or 0)
                extra["release_downloads_total"] = downloads
    except Exception:
        pass

    return extra


def _collect_via_github_api(repo: str) -> tuple[dict[str, Any], dict[str, Any]]:
    headers = _gh_headers()
    with httpx.Client(timeout=12.0) as client:
        r = client.get(f"https://api.github.com/repos/{repo}", headers=headers)
        r.raise_for_status()
        info = r.json()
        stars = int(info.get("stargazers_count") or 0)
        forks = int(info.get("forks_count") or 0)
        license_spdx = str((info.get("license") or {}).get("spdx_id") or "")

        pulls_r = client.get(f"https://api.github.com/repos/{repo}/pulls?state=open&per_page=50", headers=headers)
        open_prs = len(pulls_r.json()) if pulls_r.status_code == 200 else 0
        total_open = int(info.get("open_issues_count") or 0)
        open_issues = max(0, total_open - open_prs)
        extra = _collect_github_extra(client, repo, headers)
        return (
            {
                "stars": stars,
                "forks": forks,
                "open_issues": open_issues,
                "open_prs": open_prs,
                "license_spdx": license_spdx,
            },
            extra,
        )


def _collect_docker_hub(repo_name: str) -> int | None:
    repo_name = repo_name.strip().strip("/")
    if not repo_name:
        return None
    if "/" not in repo_name:
        repo_name = f"library/{repo_name}"
    try:
        with httpx.Client(timeout=10.0) as client:
            r = client.get(f"https://hub.docker.com/v2/repositories/{repo_name}/")
            if r.status_code == 200:
                return int(r.json().get("pull_count") or 0)
    except Exception:
        pass
    return None


def _probe_url(url: str) -> dict[str, Any]:
    t0 = time.perf_counter()
    ok = False
    status_code = 0
    try:
        with httpx.Client(timeout=10.0, follow_redirects=True) as client:
            resp = client.get(url)
            status_code = resp.status_code
            ok = 200 <= resp.status_code < 400
    except Exception:
        ok = False
    latency_ms = int((time.perf_counter() - t0) * 1000)
    return {"url": url, "ok": ok, "status_code": status_code, "latency_ms": latency_ms}


def collect_project_metrics(
    repo: str,
    homepage_url: str = "",
    tracking_config: dict[str, Any] | None = None,
    slug: str = "",
    previous_snapshot: MetricSnapshot | None = None,
) -> dict[str, Any]:
    """采集 GitHub 基础指标 + Traffic/Release + Docker Hub + SSL/多端点健康 + 一手业务注册/活跃指标。
    当外部接口或只读库短暂抖动失败时，自动沿用上次有效快照数值，避免写入全 0 污染趋势图与实验裁决。
    """
    cfg = tracking_config or {}
    gh_data = {
        "stars": previous_snapshot.stars if previous_snapshot else 0,
        "forks": previous_snapshot.forks if previous_snapshot else 0,
        "open_issues": previous_snapshot.open_issues if previous_snapshot else 0,
        "open_prs": previous_snapshot.open_prs if previous_snapshot else 0,
        "license_spdx": previous_snapshot.license_spdx if previous_snapshot else "",
    }
    extra: dict[str, Any] = {}
    if repo:
        try:
            gh_data, gh_extra = _collect_via_github_api(repo)
            extra.update(gh_extra)
        except Exception:
            try:
                info = _gh_json(["api", f"repos/{repo}"])
                issues = _gh_json(["issue", "list", "-R", repo, "--state", "open", "--limit", "50", "--json", "number"])
                prs = _gh_json(["pr", "list", "-R", repo, "--state", "open", "--limit", "50", "--json", "number"])
                gh_data = {
                    "stars": int(info.get("stargazers_count") or 0),
                    "forks": int(info.get("forks_count") or 0),
                    "open_issues": len(issues),
                    "open_prs": len(prs),
                    "license_spdx": str((info.get("license") or {}).get("spdx_id") or ""),
                }
            except Exception:
                extra["github_collect_error"] = "temporary_failure_carried_forward"
                prev_extra = previous_snapshot.extra_metrics if previous_snapshot and isinstance(previous_snapshot.extra_metrics, dict) else {}
                for gk in (
                    "gh_views_14d",
                    "gh_unique_visitors_14d",
                    "gh_clones_14d",
                    "gh_unique_cloners_14d",
                    "gh_top_referrers",
                    "latest_release_tag",
                    "release_downloads_total",
                ):
                    if gk in prev_extra and gk not in extra:
                        extra[gk] = prev_extra[gk]

    site_ok = True
    site_latency_ms = 0
    if homepage_url:
        probe = _probe_url(homepage_url)
        site_ok = bool(probe["ok"])
        site_latency_ms = int(probe["latency_ms"])
        ssl_days = _check_ssl_days_left(homepage_url)
        if ssl_days is not None:
            extra["ssl_days_left"] = ssl_days

    extra_urls = cfg.get("extra_health_urls") or []
    if isinstance(extra_urls, list) and extra_urls:
        probes = [_probe_url(str(u).strip()) for u in extra_urls[:5] if str(u).strip()]
        if probes:
            extra["extra_probes"] = probes
            if not all(p["ok"] for p in probes):
                site_ok = False

    docker_repo = str(cfg.get("docker_hub_repo") or "").strip()
    if docker_repo:
        pulls = _collect_docker_hub(docker_repo)
        if pulls is not None:
            extra["docker_pulls"] = pulls

    fp = collect_first_party_product_metrics(slug, cfg)
    adapter_failed = bool(fp.get("_product_adapter_failed"))
    exact_24h = bool(fp.get("_exact_24h"))
    exact_7d = bool(fp.get("_exact_7d"))
    no_product_source = not cfg.get("product_adapter") and not cfg.get("custom_metrics_url")
    product_fields: dict[str, int] = {}
    if adapter_failed and previous_snapshot is not None:
        for k in FIRST_CLASS_METRIC_KEYS:
            product_fields[k] = int(getattr(previous_snapshot, k, 0) or 0)
        exact_24h = True
        exact_7d = True
        prev_extra = previous_snapshot.extra_metrics if isinstance(previous_snapshot.extra_metrics, dict) else {}
        for bk, bv in prev_extra.items():
            if bk.startswith("biz_") and bk not in extra:
                extra[bk] = bv
    else:
        for k in FIRST_CLASS_METRIC_KEYS:
            val = fp.get(k)
            if isinstance(val, (int, float)) and not isinstance(val, bool):
                product_fields[k] = max(0, int(val))
            elif previous_snapshot is not None and no_product_source:
                product_fields[k] = int(getattr(previous_snapshot, k, 0) or 0)
            else:
                product_fields[k] = 0
        if previous_snapshot is not None and no_product_source:
            exact_24h = True
            exact_7d = True
            prev_extra = previous_snapshot.extra_metrics if isinstance(previous_snapshot.extra_metrics, dict) else {}
            for bk, bv in prev_extra.items():
                if bk.startswith("biz_") and bk not in extra:
                    extra[bk] = bv

    if isinstance(fp.get("extra_metrics"), dict):
        extra.update(fp["extra_metrics"])

    return {
        **gh_data,
        **product_fields,
        "site_ok": site_ok,
        "site_latency_ms": site_latency_ms,
        "extra_metrics": extra,
        "_exact_24h": exact_24h,
        "_exact_7d": exact_7d,
    }


def sync_project_prs_in_db(db: Session, project: Project) -> list[dict[str, str]]:
    """检查该项目下所有未归档任务关联的 GitHub PR 状态，已合并/关闭则自动流转任务状态。"""
    tasks = db.scalars(
        select(TaskItem).where(
            TaskItem.project_id == project.id,
            TaskItem.pr_url != "",
            TaskItem.status.notin_(["merged", "done", "closed"]),
        )
    ).all()
    if not tasks:
        return []

    headers = _gh_headers()
    synced: list[dict[str, str]] = []
    with httpx.Client(timeout=10.0) as client:
        for task in tasks:
            m = PR_URL_RE.search(task.pr_url or "")
            if not m:
                continue
            pr_repo, pr_num = m.group(1), m.group(2)
            try:
                r = client.get(f"https://api.github.com/repos/{pr_repo}/pulls/{pr_num}", headers=headers)
                if r.status_code != 200:
                    continue
                data = r.json()
                old_status = task.status
                if data.get("merged") or data.get("merged_at"):
                    task.status = "merged"
                elif data.get("state") == "closed":
                    task.status = "closed"
                if task.status != old_status:
                    synced.append({"code": task.code, "from": old_status, "to": task.status, "pr": f"#{pr_num}"})
            except Exception as exc:
                logger.debug("sync PR failed for %s: %s", task.code, exc)
    return synced
