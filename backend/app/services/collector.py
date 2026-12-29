from __future__ import annotations

import json
import subprocess
import time
from typing import Any

import httpx


def _gh_json(args: list[str]) -> Any:
    proc = subprocess.run(["gh", *args], capture_output=True, text=True, timeout=20)
    if proc.returncode != 0:
        raise RuntimeError(proc.stderr.strip() or proc.stdout.strip() or "gh cli failed")
    return json.loads(proc.stdout)


def collect_project_metrics(repo: str, homepage_url: str = "") -> dict[str, Any]:
    """通过本机已登录 gh CLI 采集 GitHub 指标（失败则回退公开 GitHub API），并探测官网健康。"""
    stars = forks = open_issues = open_prs = 0
    license_spdx = ""

    try:
        info = _gh_json(["api", f"repos/{repo}"])
        stars = int(info.get("stargazers_count") or 0)
        forks = int(info.get("forks_count") or 0)
        license_spdx = str((info.get("license") or {}).get("spdx_id") or "")
        issues = _gh_json(["issue", "list", "-R", repo, "--state", "open", "--limit", "50", "--json", "number"])
        prs = _gh_json(["pr", "list", "-R", repo, "--state", "open", "--limit", "50", "--json", "number"])
        open_issues = len(issues)
        open_prs = len(prs)
    except Exception:
        # 公开仓库回退直接调 GitHub REST API
        with httpx.Client(timeout=10.0) as client:
            r = client.get(f"https://api.github.com/repos/{repo}", headers={"Accept": "application/vnd.github+json"})
            if r.status_code == 200:
                info = r.json()
                stars = int(info.get("stargazers_count") or 0)
                forks = int(info.get("forks_count") or 0)
                open_issues = int(info.get("open_issues_count") or 0)
                license_spdx = str((info.get("license") or {}).get("spdx_id") or "")

    site_ok = True
    site_latency_ms = 0
    if homepage_url:
        t0 = time.perf_counter()
        try:
            with httpx.Client(timeout=10.0, follow_redirects=True) as client:
                resp = client.get(homepage_url)
                site_ok = 200 <= resp.status_code < 400
        except Exception:
            site_ok = False
        site_latency_ms = int((time.perf_counter() - t0) * 1000)

    return {
        "stars": stars,
        "forks": forks,
        "open_issues": open_issues,
        "open_prs": open_prs,
        "license_spdx": license_spdx,
        "site_ok": site_ok,
        "site_latency_ms": site_latency_ms,
    }
