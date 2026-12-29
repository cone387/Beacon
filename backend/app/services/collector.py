from __future__ import annotations

import json
import subprocess
import time
from typing import Any

import httpx

from ..config import settings


def _gh_json(args: list[str]) -> Any:
    proc = subprocess.run(["gh", *args], capture_output=True, text=True, timeout=20)
    if proc.returncode != 0:
        raise RuntimeError(proc.stderr.strip() or proc.stdout.strip() or "gh cli failed")
    return json.loads(proc.stdout)


def _collect_via_github_api(repo: str) -> dict[str, Any]:
    headers = {"Accept": "application/vnd.github+json", "User-Agent": "Beacon-ControlPlane"}
    if settings.github_token.strip():
        headers["Authorization"] = f"Bearer {settings.github_token.strip()}"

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
        return {
            "stars": stars,
            "forks": forks,
            "open_issues": open_issues,
            "open_prs": open_prs,
            "license_spdx": license_spdx,
        }


def collect_project_metrics(repo: str, homepage_url: str = "") -> dict[str, Any]:
    """优先使用 GITHUB_TOKEN / REST API（容器内零依赖），回退本机 gh CLI，并探测官网健康。"""
    gh_data = {"stars": 0, "forks": 0, "open_issues": 0, "open_prs": 0, "license_spdx": ""}
    try:
        gh_data = _collect_via_github_api(repo)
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
            pass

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

    return {**gh_data, "site_ok": site_ok, "site_latency_ms": site_latency_ms}
