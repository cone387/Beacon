from __future__ import annotations

from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.database import Base, get_db
from app.main import app


def _make_client() -> TestClient:
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
        future=True,
    )
    Base.metadata.create_all(bind=engine)
    TestingSession = sessionmaker(bind=engine, autoflush=False, autocommit=False, expire_on_commit=False)

    def override_get_db():
        db = TestingSession()
        try:
            yield db
        finally:
            db.close()

    app.dependency_overrides[get_db] = override_get_db
    return TestClient(app)


def test_full_control_plane_flow():
    client = _make_client()

    # 1. Health
    h = client.get("/api/v1/health")
    assert h.status_code == 200
    assert h.json()["ok"] is True

    # 2. Create project with default channels
    p = client.post(
        "/api/v1/projects",
        json={
            "slug": "demo-proj",
            "name": "DemoProj",
            "repo": "cone387/DemoProj",
            "homepage_url": "https://example.com",
            "facts_md": "# Facts\nReal feature only.",
        },
    )
    assert p.status_code == 201
    assert p.json()["ready_channels_count"] >= 5

    # 3. Create engineering & growth tasks
    t1 = client.post(
        "/api/v1/projects/demo-proj/tasks",
        json={"code": "E1", "lane": "engineering", "tier": 2, "priority": 1, "title": "Add live demo"},
    )
    assert t1.status_code == 201
    t2 = client.post(
        "/api/v1/projects/demo-proj/tasks",
        json={"code": "G1", "lane": "growth", "tier": 1, "priority": 1, "title": "Launch on V2EX", "channel_key": "v2ex"},
    )
    assert t2.status_code == 201

    # 4. Create approval action (without external network call) and resolve it
    a = client.post(
        "/api/v1/projects/demo-proj/actions",
        json={
            "action_id": "act-test-1",
            "kind": "approve_proposal",
            "target_code": "E1",
            "title": "Approve E1",
            "summary": "Pick plan A or B",
            "buttons": [
                {"label": "Plan A", "choice": "plan_a", "type": "primary"},
                {"label": "Defer", "choice": "defer", "type": "danger"},
            ],
            "send_feishu_card": False,
            "also_remind": False,
        },
    )
    assert a.status_code == 201
    assert a.json()["status"] == "pending"

    r = client.post(
        "/api/v1/actions/act-test-1/resolve",
        json={"choice": "plan_a", "choice_label": "Plan A", "resolved_via": "test_silent"},
    )
    assert r.status_code == 200
    assert r.json()["status"] == "resolved"
    assert r.json()["choice"] == "plan_a"

    # Task E1 should automatically transition to approved
    tasks = client.get("/api/v1/projects/demo-proj/tasks?lane=engineering").json()
    assert tasks[0]["status"] == "approved"
    assert tasks[0]["selected_option"] == "plan_a"

    # 5. Publish on V2EX channel and verify cooldown lock activates
    pub = client.post(
        "/api/v1/projects/demo-proj/channels/v2ex/publish",
        json={"post_url": "https://www.v2ex.com/t/123456", "event_note": "V2EX 首发"},
    )
    assert pub.status_code == 200
    assert pub.json()["is_eligible"] is False
    assert pub.json()["cooldown_remaining_days"] >= 29

    # Metrics should include the publish event anchor
    metrics = client.get("/api/v1/projects/demo-proj/metrics").json()
    assert len(metrics) == 1
    assert metrics[0]["event_note"] == "V2EX 首发"

    # 6. Feedback CRUD
    fb = client.post(
        "/api/v1/projects/demo-proj/feedback",
        json={"category": "feature_request", "source": "v2ex", "content": "Need Flomo import"},
    )
    assert fb.status_code == 201
    fb_id = fb.json()["id"]
    upd = client.patch(f"/api/v1/projects/demo-proj/feedback/{fb_id}", json={"status": "triaged"})
    assert upd.status_code == 200
    assert upd.json()["status"] == "triaged"


def test_oidc_and_api_token_protection(monkeypatch):
    from app.config import settings

    client = _make_client()
    monkeypatch.setattr(settings, "oidc_issuer", "https://auth.example.com/application/o/beacon/")
    monkeypatch.setattr(settings, "oidc_client_id", "beacon-client")
    monkeypatch.setattr(settings, "beacon_api_token", "secret-agent-token")

    # 1. Public endpoints remain accessible
    assert client.get("/api/v1/health").status_code == 200
    me = client.get("/api/v1/auth/me")
    assert me.status_code == 200
    assert me.json()["oidc_enabled"] is True
    assert me.json()["authenticated"] is False

    # 2. Protected API returns 401 without session or token
    assert client.get("/api/v1/projects").status_code == 401

    # 3. Valid machine API token passes
    ok = client.get("/api/v1/projects", headers={"Authorization": "Bearer secret-agent-token"})
    assert ok.status_code == 200

    # 4. Invalid token fails
    bad = client.get("/api/v1/projects", headers={"Authorization": "Bearer wrong"})
    assert bad.status_code == 401

    # 5. Headless endpoints validate email & password rules cleanly without external network
    bad_email = client.post("/auth/password-login", json={"email": "not-an-email", "password": "secret"})
    assert bad_email.status_code == 400
    assert "邮箱" in bad_email.json()["detail"]

    short_pw = client.post("/auth/register", json={"email": "user@cone387.top", "password": "123"})
    assert short_pw.status_code == 400
    assert "8 位" in short_pw.json()["detail"]

    bad_otp = client.post("/auth/otp-login/verify", json={"otpToken": "expired-token", "code": "123456"})
    assert bad_otp.status_code == 401


def test_action_dispatch_queue_lifecycle():
    client = _make_client()

    # Create project
    p = client.post(
        "/api/v1/projects",
        json={"slug": "bbtalk-test", "name": "BBTalk", "repo": "cone387/BBTalk"},
    )
    assert p.status_code == 201

    # Add bilibili channel
    ch = client.post(
        "/api/v1/projects/bbtalk-test/channels",
        json={"channel_key": "bilibili", "label": "Bilibili", "url": "https://member.bilibili.com"},
    )
    assert ch.status_code == 201

    # Create channel_handoff action
    a = client.post(
        "/api/v1/projects/bbtalk-test/actions",
        json={
            "action_id": "handoff-bili-1",
            "kind": "channel_handoff",
            "target_code": "bilibili",
            "title": "B 站扫码接力",
            "summary": "请扫码登录",
            "buttons": [
                {"label": "已扫码登录，继续", "choice": "resume", "type": "primary"},
                {"label": "跳过换下一棒", "choice": "skip_blocked", "type": "danger"},
            ],
            "send_feishu_card": False,
            "also_remind": False,
        },
    )
    assert a.status_code == 201
    assert a.json()["dispatch_status"] == "none"

    # Resolve with resume -> enters dispatch queue
    r = client.post(
        "/api/v1/actions/handoff-bili-1/resolve",
        json={"choice": "resume", "choice_label": "已扫码登录，继续", "resolved_via": "web_ui"},
    )
    assert r.status_code == 200
    assert r.json()["dispatch_status"] == "queued"

    # Dispatch queue returns it
    q = client.get("/api/v1/actions/dispatch-queue")
    assert q.status_code == 200
    assert [x["action_id"] for x in q.json()] == ["handoff-bili-1"]

    # Claim transitions queued -> running; second claim returns 409
    c1 = client.post(
        "/api/v1/actions/handoff-bili-1/claim",
        json={"runner_id": "lingke-win-16g", "conversation_id": "conv-123"},
    )
    assert c1.status_code == 200
    assert c1.json()["dispatch_status"] == "running"
    assert c1.json()["dispatch_runner"] == "lingke-win-16g"

    c2 = client.post("/api/v1/actions/handoff-bili-1/claim", json={"runner_id": "other"})
    assert c2.status_code == 409

    # Complete transitions running -> done
    done = client.post(
        "/api/v1/actions/handoff-bili-1/complete",
        json={
            "success": True,
            "result": "视频已上传并填表完毕",
            "execution_url": "https://member.bilibili.com/platform/upload/video/frame",
            "notify": False,
        },
    )
    assert done.status_code == 200
    assert done.json()["dispatch_status"] == "done"
    assert done.json()["execution_url"] == "https://member.bilibili.com/platform/upload/video/frame"

    # Requeue puts it back in dispatch queue
    rq = client.post("/api/v1/actions/handoff-bili-1/requeue", json={"note": "retry"})
    assert rq.status_code == 200
    assert rq.json()["dispatch_status"] == "queued"
    q2 = client.get("/api/v1/actions/dispatch-queue")
    assert [x["action_id"] for x in q2.json()] == ["handoff-bili-1"]


def test_notification_toggles_and_manual_trigger():
    client = _make_client()

    # 1. Default notification settings are all enabled
    s0 = client.get("/api/v1/settings/notifications")
    assert s0.status_code == 200
    data0 = s0.json()
    assert data0["feishu_enabled"] is True
    assert data0["bark_enabled"] is True
    assert data0["dingtalk_enabled"] is True
    assert data0["notify_on_action_created"] is True
    assert data0["notify_on_action_completed"] is True

    # 2. Disable dingtalk & feishu and verify persistence + test endpoint respects disabled on "all"
    s1 = client.patch(
        "/api/v1/settings/notifications",
        json={"feishu_enabled": False, "dingtalk_enabled": False, "bark_enabled": False},
    )
    assert s1.status_code == 200
    assert s1.json()["feishu_enabled"] is False
    assert s1.json()["bark_enabled"] is False
    assert s1.json()["dingtalk_enabled"] is False

    test_all = client.post("/api/v1/settings/notifications/test", json={"channel": "all"})
    assert test_all.status_code == 200
    assert test_all.json()["ok"] is False
    statuses = {r["channel"]: r["status"] for r in test_all.json()["results"]}
    assert statuses == {"feishu": "disabled", "bark": "disabled", "dingtalk": "disabled"}

    # 3. Project per-project notify_enabled toggle
    p = client.post(
        "/api/v1/projects",
        json={"slug": "bbtalk", "name": "BBTalk", "repo": "cone387/BBTalk", "homepage_url": "https://bbtalk.space"},
    )
    assert p.status_code == 201
    assert p.json()["notify_enabled"] is True

    p_muted = client.patch("/api/v1/projects/bbtalk", json={"notify_enabled": False})
    assert p_muted.status_code == 200
    assert p_muted.json()["notify_enabled"] is False

    # 4. Manual trigger enqueues manual_run directly in dispatch queue
    trig = client.post(
        "/api/v1/projects/bbtalk/trigger",
        json={"mode": "optimize_loop", "focus": "优化官网转化漏斗与安装引导"},
    )
    assert trig.status_code == 201
    body = trig.json()
    assert body["kind"] == "manual_run"
    assert body["status"] == "resolved"
    assert body["dispatch_status"] == "queued"
    assert body["choice"] == "optimize_loop"
    assert body["detail"] == "优化官网转化漏斗与安装引导"

    q = client.get("/api/v1/actions/dispatch-queue?project_slug=bbtalk")
    assert q.status_code == 200
    assert len(q.json()) == 1
    assert q.json()[0]["action_id"] == body["action_id"]


def test_task_run_feedback_promote_and_post_tracking_flow():
    client = _make_client()

    # 1. Create project with tracking_config
    p = client.post(
        "/api/v1/projects",
        json={
            "slug": "simmer-test",
            "name": "Simmer",
            "repo": "cone387/simmer",
            "homepage_url": "https://simmer.cone387.top",
            "tracking_config": {"docker_hub_repo": "cone387/simmer", "auto_collect_enabled": True},
        },
    )
    assert p.status_code == 201
    assert p.json()["tracking_config"]["docker_hub_repo"] == "cone387/simmer"

    # 2. Record baseline metric with extra_metrics
    m = client.post(
        "/api/v1/projects/simmer-test/metrics",
        json={"stars": 10, "extra_metrics": {"biz_uv": 120, "biz_signups": 14}},
    )
    assert m.status_code == 201
    assert m.json()["extra_metrics"]["biz_uv"] == 120

    # 3. Create feedback, promote to engineering task with dispatch_now=True
    fb = client.post(
        "/api/v1/projects/simmer-test/feedback",
        json={
            "category": "conversion_blocker",
            "source": "v2ex",
            "content": "官网缺少 og:image 分享封面，微信转发无预览图",
            "source_url": "https://www.v2ex.com/t/999001",
        },
    )
    assert fb.status_code == 201
    fb_id = fb.json()["id"]

    promoted = client.post(
        f"/api/v1/projects/simmer-test/feedback/{fb_id}/promote",
        json={"lane": "engineering", "tier": 1, "priority": 1, "dispatch_now": True},
    )
    assert promoted.status_code == 200
    pdata = promoted.json()
    assert pdata["feedback"]["status"] == "triaged"
    assert pdata["feedback"]["linked_task_code"] == "E1"
    assert pdata["task"]["code"] == "E1"
    assert pdata["task"]["status"] == "approved"
    assert pdata["action"]["dispatch_status"] == "queued"

    # 4. Create another feedback -> ignore -> delete
    fb2 = client.post(
        "/api/v1/projects/simmer-test/feedback",
        json={"category": "feature_request", "source": "manual", "content": "Spam feedback"},
    )
    fb2_id = fb2.json()["id"]
    ign = client.patch(f"/api/v1/projects/simmer-test/feedback/{fb2_id}", json={"status": "ignored"})
    assert ign.status_code == 200
    assert ign.json()["status"] == "ignored"
    del_fb = client.delete(f"/api/v1/projects/simmer-test/feedback/{fb2_id}")
    assert del_fb.status_code == 204

    # 5. One-click run on a pending task directly enqueues dispatch
    t2 = client.post(
        "/api/v1/projects/simmer-test/tasks",
        json={"code": "E2", "lane": "engineering", "tier": 1, "priority": 2, "title": "Optimize onboarding"},
    )
    assert t2.status_code == 201
    t2_id = t2.json()["id"]
    run_res = client.post(f"/api/v1/projects/simmer-test/tasks/{t2_id}/run", json={"focus": "mobile first"})
    assert run_res.status_code == 201
    assert run_res.json()["dispatch_status"] == "queued"
    assert run_res.json()["target_code"] == "E2"

    # 6. Publish on channel -> automatically creates PublishedPost with UTM link
    pub = client.post(
        "/api/v1/projects/simmer-test/channels/linux_do/publish",
        json={
            "post_url": "https://linux.do/t/topic/88888",
            "title": "Simmer 文火冷启动分享",
            "event_note": "Linux.do 首发",
            "track_days": 7,
        },
    )
    assert pub.status_code == 200
    posts = client.get("/api/v1/projects/simmer-test/posts").json()
    assert len(posts) == 1
    post = posts[0]
    assert post["channel_key"] == "linux_do"
    assert post["tracking_status"] == "active"
    assert post["supports_auto_collect"] is True
    assert "utm_source=linux_do" in post["utm_url"]
    assert post["baseline_stars"] == 10

    # 7. Bump stars to 18 and push a post snapshot with new_comments synced to feedback pool
    client.post("/api/v1/projects/simmer-test/metrics", json={"stars": 18})
    snap_res = client.post(
        f"/api/v1/projects/simmer-test/posts/{post['id']}/snapshots",
        json={
            "is_alive": True,
            "views": 1520,
            "likes": 64,
            "bookmarks": 31,
            "comments": 12,
            "clicks": 95,
            "new_comments": ["希望支持导出 Markdown 周报"],
            "sync_comments_to_feedback": True,
        },
    )
    assert snap_res.status_code == 201
    updated_post = snap_res.json()
    assert updated_post["latest_views"] == 1520
    assert updated_post["latest_likes"] == 64
    assert updated_post["star_delta_7d"] == 8
    assert updated_post["snapshots_count"] == 1

    # Verify comment synced into feedback pool
    fbs = client.get("/api/v1/projects/simmer-test/feedback?status=open").json()
    assert any("导出 Markdown 周报" in x["content"] for x in fbs)

    # 8. Archive & delete post
    arch = client.patch(f"/api/v1/projects/simmer-test/posts/{post['id']}", json={"tracking_status": "archived"})
    assert arch.status_code == 200
    assert arch.json()["tracking_status"] == "archived"

    # Health exposes scheduler info
    health = client.get("/api/v1/health").json()
    assert "scheduler" in health
    assert health["scheduler"]["metric_interval_minutes"] >= 1


def test_channel_dispatch_blitz_trigger_and_bilibili_support():
    from app.services.post_collector import supports_auto_collect

    client = _make_client()
    p = client.post(
        "/api/v1/projects",
        json={"slug": "bbtalk-blitz", "name": "BBTalk", "repo": "cone387/BBTalk", "homepage_url": "https://bbtalk.space"},
    )
    assert p.status_code == 201

    # 1. One-click channel dispatch queues channel_publish for local runner
    disp = client.post(
        "/api/v1/projects/bbtalk-blitz/channels/juejin/dispatch",
        json={"focus": "突出防偷窥锁屏与全端架构"},
    )
    assert disp.status_code == 201
    d = disp.json()
    assert d["kind"] == "manual_run"
    assert d["choice"] == "channel_publish"
    assert d["target_code"] == "juejin"
    assert d["dispatch_status"] == "queued"
    assert "防偷窥" in d["detail"]

    # 2. Blitz manual trigger queues multi-channel launch sprint
    blitz = client.post(
        "/api/v1/projects/bbtalk-blitz/trigger",
        json={"mode": "blitz", "focus": "优先发小红书、掘金、Reddit"},
    )
    assert blitz.status_code == 201
    assert blitz.json()["choice"] == "blitz"
    assert blitz.json()["dispatch_status"] == "queued"

    # 3. Bilibili BV URLs are recognized as auto-collectible
    assert supports_auto_collect("https://www.bilibili.com/video/BV1pg26zDEAz/") is True




