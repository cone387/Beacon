from __future__ import annotations

import logging
import re
from datetime import datetime, timedelta, timezone
from typing import Any
from urllib.parse import parse_qsl, urlencode, urlparse, urlunparse

import httpx
from sqlalchemy import desc, select
from sqlalchemy.orm import Session

from ..config import settings
from ..models import FeedbackEntry, MetricSnapshot, PostMetricSnapshot, PublishedPost

logger = logging.getLogger("beacon.post_collector")

GH_ISSUE_RE = re.compile(r"github\.com/([^/]+/[^/]+)/(?:issues|pull)/(\d+)", re.IGNORECASE)
DISCOURSE_RE = re.compile(r"^https?://(linux\.do|meta\.discourse\.org|[^/]+)/t/[^?#]+/(\d+)(?:/\d+)?", re.IGNORECASE)
V2EX_RE = re.compile(r"v2ex\.com/t/(\d+)", re.IGNORECASE)
REDDIT_RE = re.compile(r"reddit\.com/r/[^/]+/comments/([a-z0-9]+)", re.IGNORECASE)
JUEJIN_RE = re.compile(r"juejin\.cn/post/(\d+)", re.IGNORECASE)
HN_RE = re.compile(r"news\.ycombinator\.com/item\?id=(\d+)", re.IGNORECASE)
BILIBILI_RE = re.compile(r"bilibili\.com/video/(BV[0-9A-Za-z]+)", re.IGNORECASE)

USER_AGENT = "Beacon-GrowthControlPlane/0.3 (+https://beacon.cone387.top)"


def _ensure_utc(dt: datetime | None) -> datetime | None:
    if dt is None:
        return None
    return dt if dt.tzinfo is not None else dt.replace(tzinfo=timezone.utc)


def build_utm_url(base_url: str, channel_key: str, campaign: str) -> str:
    base = (base_url or "").strip()
    if not base:
        return ""
    parsed = urlparse(base)
    if not parsed.scheme or not parsed.netloc:
        return ""
    params = dict(parse_qsl(parsed.query, keep_blank_values=True))
    params["utm_source"] = channel_key
    params["utm_medium"] = "community"
    params["utm_campaign"] = campaign
    return urlunparse(parsed._replace(query=urlencode(params)))


def supports_auto_collect(post_url: str) -> bool:
    url = (post_url or "").strip()
    if not url:
        return False
    if GH_ISSUE_RE.search(url):
        return True
    if V2EX_RE.search(url):
        return True
    if REDDIT_RE.search(url):
        return True
    if JUEJIN_RE.search(url):
        return True
    if HN_RE.search(url):
        return True
    if BILIBILI_RE.search(url):
        return True
    if "linux.do/t/" in url.lower():
        return True
    return False


def _collect_github_issue(repo: str, num: str) -> dict[str, Any]:
    headers = {"Accept": "application/vnd.github+json", "User-Agent": USER_AGENT}
    if settings.github_token.strip():
        headers["Authorization"] = f"Bearer {settings.github_token.strip()}"
    with httpx.Client(timeout=12.0) as client:
        r = client.get(f"https://api.github.com/repos/{repo}/issues/{num}", headers=headers)
        if r.status_code == 404:
            return {"is_alive": False, "error": "GitHub Issue/PR 不存在或已删除"}
        r.raise_for_status()
        d = r.json()
        reactions = d.get("reactions") or {}
        likes = int(reactions.get("total_count") or 0)
        comments = int(d.get("comments") or 0)
        recent_comments: list[str] = []
        if comments > 0:
            cr = client.get(f"https://api.github.com/repos/{repo}/issues/{num}/comments?per_page=5", headers=headers)
            if cr.status_code == 200 and isinstance(cr.json(), list):
                for c in cr.json()[-5:]:
                    author = (c.get("user") or {}).get("login") or "user"
                    body = str(c.get("body") or "").strip().replace("\r\n", " ").replace("\n", " ")
                    if body:
                        recent_comments.append(f"@{author}: {body[:200]}")
        return {
            "supported": True,
            "is_alive": True,
            "title": str(d.get("title") or ""),
            "views": 0,
            "likes": likes,
            "bookmarks": 0,
            "comments": comments,
            "shares": 0,
            "extra_data": {
                "platform": "github",
                "state": d.get("state", ""),
                "recent_comments": recent_comments,
            },
        }


def _collect_discourse(url: str) -> dict[str, Any]:
    clean = url.split("?")[0].rstrip("/")
    # Normalize /t/slug/123/4 -> /t/slug/123.json
    parts = clean.split("/")
    if len(parts) >= 2 and parts[-1].isdigit() and parts[-2].isdigit():
        clean = "/".join(parts[:-1])
    json_url = f"{clean}.json"
    with httpx.Client(timeout=12.0, follow_redirects=True, headers={"User-Agent": USER_AGENT}) as client:
        r = client.get(json_url)
        if r.status_code in (404, 410):
            return {"supported": True, "is_alive": False, "error": f"帖子返回 HTTP {r.status_code}（可能已删除或不可见）"}
        if r.status_code in (401, 403):
            return {
                "supported": False,
                "is_alive": True,
                "error": "该板块需要登录权限，请通过本机 Chrome 巡检或手动补录快照",
            }
        r.raise_for_status()
        d = r.json()
        posts = (d.get("post_stream") or {}).get("posts") or []
        recent_comments: list[str] = []
        for p in posts[1:6]:
            user = p.get("username") or "member"
            raw = re.sub(r"<[^>]+>", " ", str(p.get("cooked") or "")).strip()
            raw = re.sub(r"\s+", " ", raw)
            if raw:
                recent_comments.append(f"@{user}: {raw[:200]}")
        posts_count = int(d.get("posts_count") or 1)
        return {
            "supported": True,
            "is_alive": not bool(d.get("deleted_at")),
            "title": str(d.get("title") or ""),
            "views": int(d.get("views") or 0),
            "likes": int(d.get("like_count") or 0),
            "bookmarks": int(d.get("bookmark_count") or 0),
            "comments": max(0, posts_count - 1),
            "shares": 0,
            "extra_data": {
                "platform": "discourse",
                "closed": bool(d.get("closed")),
                "recent_comments": recent_comments,
            },
        }


def _collect_v2ex(topic_id: str) -> dict[str, Any]:
    with httpx.Client(timeout=12.0, headers={"User-Agent": USER_AGENT}) as client:
        r = client.get(f"https://www.v2ex.com/api/topics/show.json?id={topic_id}")
        if r.status_code == 404:
            return {"supported": True, "is_alive": False, "error": "V2EX 主题不存在或已下沉"}
        r.raise_for_status()
        arr = r.json()
        if not isinstance(arr, list) or not arr:
            return {"supported": True, "is_alive": False, "error": "V2EX API 返回为空（可能需登录或已移除）"}
        d = arr[0]
        return {
            "supported": True,
            "is_alive": True,
            "title": str(d.get("title") or ""),
            "views": 0,
            "likes": 0,
            "bookmarks": 0,
            "comments": int(d.get("replies") or 0),
            "shares": 0,
            "extra_data": {
                "platform": "v2ex",
                "node": (d.get("node") or {}).get("name", ""),
            },
        }


def _collect_reddit(url: str) -> dict[str, Any]:
    clean = url.split("?")[0].rstrip("/")
    json_url = f"{clean}.json"
    with httpx.Client(timeout=12.0, follow_redirects=True, headers={"User-Agent": USER_AGENT}) as client:
        r = client.get(json_url)
        if r.status_code == 404:
            return {"supported": True, "is_alive": False, "error": "Reddit 帖子不存在"}
        r.raise_for_status()
        arr = r.json()
        post_data = (((arr[0] or {}).get("data") or {}).get("children") or [{}])[0].get("data") or {}
        removed = bool(post_data.get("removed_by_category"))
        recent_comments: list[str] = []
        if len(arr) > 1:
            children = ((arr[1] or {}).get("data") or {}).get("children") or []
            for ch in children[:5]:
                cd = ch.get("data") or {}
                body = str(cd.get("body") or "").strip().replace("\n", " ")
                if body:
                    recent_comments.append(f"u/{cd.get('author', 'user')}: {body[:200]}")
        return {
            "supported": True,
            "is_alive": not removed,
            "title": str(post_data.get("title") or ""),
            "views": 0,
            "likes": int(post_data.get("score") or 0),
            "bookmarks": 0,
            "comments": int(post_data.get("num_comments") or 0),
            "shares": int(post_data.get("num_crossposts") or 0),
            "extra_data": {
                "platform": "reddit",
                "upvote_ratio": post_data.get("upvote_ratio"),
                "removed_by": post_data.get("removed_by_category") or "",
                "recent_comments": recent_comments,
            },
        }


def _collect_juejin(article_id: str) -> dict[str, Any]:
    with httpx.Client(timeout=12.0, headers={"User-Agent": USER_AGENT}) as client:
        r = client.post(
            "https://api.juejin.cn/content_api/v1/article/detail",
            json={"article_id": article_id},
        )
        r.raise_for_status()
        body = r.json()
        info = ((body.get("data") or {}).get("article_info")) or {}
        if not info:
            return {"supported": True, "is_alive": False, "error": "掘金文章不存在或审核未通过"}
        return {
            "supported": True,
            "is_alive": True,
            "title": str(info.get("title") or ""),
            "views": int(info.get("view_count") or 0),
            "likes": int(info.get("digg_count") or 0),
            "bookmarks": int(info.get("collect_count") or 0),
            "comments": int(info.get("comment_count") or 0),
            "shares": 0,
            "extra_data": {"platform": "juejin", "audit_status": info.get("audit_status")},
        }


def _collect_hn(item_id: str) -> dict[str, Any]:
    with httpx.Client(timeout=10.0, headers={"User-Agent": USER_AGENT}) as client:
        r = client.get(f"https://hacker-news.firebaseio.com/v0/item/{item_id}.json")
        r.raise_for_status()
        d = r.json() or {}
        if not d or d.get("deleted") or d.get("dead"):
            return {"supported": True, "is_alive": False, "error": "HN 帖子已删除或被标记 dead"}
        return {
            "supported": True,
            "is_alive": True,
            "title": str(d.get("title") or ""),
            "views": 0,
            "likes": int(d.get("score") or 0),
            "bookmarks": 0,
            "comments": int(d.get("descendants") or 0),
            "shares": 0,
            "extra_data": {"platform": "hackernews"},
        }


def _collect_bilibili(bvid: str) -> dict[str, Any]:
    headers = {
        "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/126.0.0.0 Safari/537.36",
        "Referer": f"https://www.bilibili.com/video/{bvid}/",
    }
    with httpx.Client(timeout=12.0, headers=headers) as client:
        r = client.get(f"https://api.bilibili.com/x/web-interface/view?bvid={bvid}")
        r.raise_for_status()
        body = r.json() or {}
        code = body.get("code")
        if code in (-404, 62002, 62004):
            return {"supported": True, "is_alive": False, "error": "B 站稿件不可见或已删除"}
        if code != 0:
            return {"supported": True, "is_alive": True, "error": f"B 站接口返回异常 (code={code})"}
        data = body.get("data") or {}
        stat = data.get("stat") or {}
        return {
            "supported": True,
            "is_alive": True,
            "title": str(data.get("title") or ""),
            "views": int(stat.get("view") or 0),
            "likes": int(stat.get("like") or 0),
            "bookmarks": int(stat.get("favorite") or 0),
            "comments": int(stat.get("reply") or 0),
            "shares": int(stat.get("share") or 0),
            "extra_data": {
                "platform": "bilibili",
                "bvid": bvid,
                "coin": int(stat.get("coin") or 0),
                "danmaku": int(stat.get("danmaku") or 0),
            },
        }


def collect_post_metrics_from_web(post_url: str) -> dict[str, Any]:
    """按平台公开 API 采集单条帖子的互动与存活数据（绝不绕过反爬/验证码）。"""
    url = (post_url or "").strip()
    try:
        if m := GH_ISSUE_RE.search(url):
            return _collect_github_issue(m.group(1), m.group(2))
        if "linux.do/t/" in url.lower():
            return _collect_discourse(url)
        if m := V2EX_RE.search(url):
            return _collect_v2ex(m.group(1))
        if REDDIT_RE.search(url):
            return _collect_reddit(url)
        if m := JUEJIN_RE.search(url):
            return _collect_juejin(m.group(1))
        if m := HN_RE.search(url):
            return _collect_hn(m.group(1))
        if m := BILIBILI_RE.search(url):
            return _collect_bilibili(m.group(1))
        return {
            "supported": False,
            "is_alive": True,
            "error": "该平台暂不支持免登录自动抓取（如小红书/知乎/即刻/公众号），可在后台查看后点「手动更新数据」",
        }
    except Exception as exc:
        logger.warning("collect post metrics failed for %s: %s", url, exc)
        return {"supported": True, "is_alive": True, "error": f"数据刷新失败：{str(exc)[:180]}"}


def record_post_snapshot_in_db(
    db: Session,
    post: PublishedPost,
    *,
    is_alive: bool = True,
    views: int = 0,
    likes: int = 0,
    bookmarks: int = 0,
    comments: int = 0,
    shares: int = 0,
    clicks: int = 0,
    extra_data: dict[str, Any] | None = None,
    title: str = "",
    error_note: str = "",
    new_comments: list[str] | None = None,
    sync_comments_to_feedback: bool = False,
) -> PostMetricSnapshot:
    """持久化帖子快照、更新最新聚合字段与 7 日 Star 归因，并在超过追踪期后自动归档。"""
    now = datetime.now(timezone.utc)
    snap = PostMetricSnapshot(
        post_id=post.id,
        recorded_at=now,
        is_alive=is_alive,
        views=max(0, int(views)),
        likes=max(0, int(likes)),
        bookmarks=max(0, int(bookmarks)),
        comments=max(0, int(comments)),
        shares=max(0, int(shares)),
        clicks=max(0, int(clicks)),
        extra_data=extra_data or {},
    )
    db.add(snap)

    post.last_checked_at = now
    post.is_alive = is_alive
    post.latest_views = max(post.latest_views, snap.views) if snap.views > 0 else post.latest_views
    post.latest_likes = snap.likes if snap.likes > 0 or post.latest_likes == 0 else post.latest_likes
    post.latest_bookmarks = snap.bookmarks if snap.bookmarks > 0 or post.latest_bookmarks == 0 else post.latest_bookmarks
    post.latest_comments = max(post.latest_comments, snap.comments) if snap.comments > 0 else post.latest_comments
    post.latest_shares = max(post.latest_shares, snap.shares) if snap.shares > 0 else post.latest_shares
    post.latest_clicks = max(post.latest_clicks, snap.clicks) if snap.clicks > 0 else post.latest_clicks
    if title and not post.title:
        post.title = title[:240]
    post.last_error = error_note

    # Compute star delta relative to publish baseline
    latest_metric = db.scalar(
        select(MetricSnapshot)
        .where(MetricSnapshot.project_id == post.project_id)
        .order_by(desc(MetricSnapshot.recorded_at), desc(MetricSnapshot.id))
        .limit(1)
    )
    if latest_metric is not None:
        post.star_delta_7d = max(0, int(latest_metric.stars) - int(post.baseline_stars))

    if not is_alive:
        post.tracking_status = "deleted"
    else:
        until = _ensure_utc(post.tracking_until)
        if until is not None and now >= until and post.tracking_status == "active":
            post.tracking_status = "archived"

    if sync_comments_to_feedback and new_comments:
        for raw in new_comments:
            text = str(raw).strip()
            if not text:
                continue
            exists = db.scalar(
                select(FeedbackEntry.id).where(
                    FeedbackEntry.project_id == post.project_id,
                    FeedbackEntry.source_url == post.post_url,
                    FeedbackEntry.content == text,
                )
            )
            if not exists:
                db.add(
                    FeedbackEntry(
                        project_id=post.project_id,
                        category="feature_request",
                        source=post.channel_key,
                        content=text,
                        source_url=post.post_url,
                        status="open",
                    )
                )

    db.commit()
    db.refresh(snap)
    db.refresh(post)
    return snap


def is_post_due_for_check(post: PublishedPost, now: datetime | None = None) -> bool:
    """按黄金衰变曲线判断活跃帖子是否到达下次自动回采窗口（T+2h / 6h / 12h / 24h，满 7 天结案归档）。"""
    if post.tracking_status != "active":
        return False
    cur = now or datetime.now(timezone.utc)
    pub = _ensure_utc(post.published_at) or cur
    last = _ensure_utc(post.last_checked_at)
    until = _ensure_utc(post.tracking_until)

    if until is not None and cur >= until:
        return True
    if last is None:
        return (cur - pub) >= timedelta(minutes=30)

    age_hours = max(0.0, (cur - pub).total_seconds() / 3600.0)
    if age_hours < 6:
        interval = timedelta(hours=2)
    elif age_hours < 24:
        interval = timedelta(hours=6)
    elif age_hours < 72:
        interval = timedelta(hours=12)
    else:
        interval = timedelta(hours=24)
    return (cur - last) >= interval
