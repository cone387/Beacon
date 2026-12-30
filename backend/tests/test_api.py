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


