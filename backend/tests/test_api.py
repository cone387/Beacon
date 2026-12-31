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


def test_first_party_metrics_experiments_playbook_and_multi_agent_dispatch():
    client = _make_client()

    # 1. Create project with north_star_metric = registered_users
    p = client.post(
        "/api/v1/projects",
        json={
            "slug": "simmer-growth",
            "name": "Simmer",
            "repo": "cone387/simmer",
            "homepage_url": "https://simmer.cone387.top",
            "north_star_metric": "registered_users",
        },
    )
    assert p.status_code == 201
    assert p.json()["north_star_metric"] == "registered_users"

    # 2. Record first-party user metrics
    m1 = client.post(
        "/api/v1/projects/simmer-growth/metrics",
        json={
            "registered_users": 3,
            "new_users_7d": 1,
            "dau": 1,
            "wau": 2,
            "activated_users": 1,
            "paid_users": 0,
            "core_actions_7d": 12,
        },
    )
    assert m1.status_code == 201
    assert m1.json()["registered_users"] == 3
    assert m1.json()["wau"] == 2

    proj_detail = client.get("/api/v1/projects/simmer-growth").json()
    assert proj_detail["latest_registered_users"] == 3
    assert proj_detail["latest_wau"] == 2

    # 3. Agent context exposes real metrics + bottleneck diagnosis (low activation 1/3 = 33.3%)
    ctx = client.get("/api/v1/projects/simmer-growth/agent-context").json()
    assert ctx["latest_metrics"]["registered_users"] == 3
    assert any(b["recommended_role"] == "cro" for b in ctx["bottlenecks"])

    # 4. Create & start a growth experiment bound to registered_users (baseline auto-snaps to 3)
    exp_res = client.post(
        "/api/v1/projects/simmer-growth/experiments",
        json={
            "title": "即刻测 OPC 商机长图切口",
            "agent_role": "content",
            "strategy_tag": "opc_opportunity_hook",
            "hypothesis": "展示真实跑出的商机报告长图，7 天内将注册用户从 3 提升到 10",
            "execution_plan": "用 Simmer 导出 1080px 暖纸长图发即刻独立开发圈子",
            "target_metric": "registered_users",
            "target_value": 10,
            "observation_days": 7,
            "start_now": True,
            "dispatch_agent": True,
        },
    )
    assert exp_res.status_code == 201
    exp = exp_res.json()
    assert exp["code"] == "EXP-1"
    assert exp["status"] == "running"
    assert exp["baseline_value"] == 3.0
    assert exp["target_value"] == 10.0

    # Verify dispatch queue received agent:content action
    q = client.get("/api/v1/actions/dispatch-queue?project_slug=simmer-growth").json()
    assert any(a["choice"] == "agent:content" and a["target_code"] == "EXP-1" for a in q)

    # 5. Simulate partial result (registered_users reaches 5 < target 10) -> auto-evaluate as LOST + anti_pattern memory
    client.post("/api/v1/projects/simmer-growth/metrics", json={"registered_users": 5, "wau": 4, "activated_users": 3})
    ev = client.post(
        f"/api/v1/projects/simmer-growth/experiments/{exp['id']}/evaluate",
        json={
            "verdict_summary": "长图点赞多但未附免登录体验链接导致注册转化不及预期",
            "next_mutation": "改在首屏配免登录样板直达链接重测",
            "auto_record_memory": True,
        },
    )
    assert ev.status_code == 200
    ev_body = ev.json()
    assert ev_body["experiment"]["status"] == "lost"
    assert ev_body["experiment"]["actual_value"] == 5.0
    assert ev_body["memory"]["memory_type"] == "anti_pattern"
    assert ev_body["memory"]["source_experiment_code"] == "EXP-1"

    # 6. Mutate EXP-1 -> EXP-2 with fresh baseline=5 and mark EXP-1 as mutated
    mut = client.post(
        f"/api/v1/projects/simmer-growth/experiments/{exp['id']}/mutate",
        json={
            "title": "即刻长图 + 免登录样板直达链接",
            "strategy_tag": "opc_hook_with_sandbox",
            "hypothesis": "降低体验门槛后注册用户从 5 提升至 12",
            "target_value": 12,
            "observation_days": 5,
            "start_now": True,
            "dispatch_agent": False,
        },
    )
    assert mut.status_code == 200
    assert mut.json()["parent"]["status"] == "mutated"
    exp2 = mut.json()["experiment"]
    assert exp2["code"] == "EXP-2"
    assert exp2["baseline_value"] == 5.0
    assert exp2["parent_experiment_id"] == exp["id"]

    # 7. Simulate EXP-2 winning (registered_users hits 14 >= 12) -> auto-writes winning_playbook!
    client.post("/api/v1/projects/simmer-growth/metrics", json={"registered_users": 14, "wau": 9, "activated_users": 8})
    ev2 = client.post(
        f"/api/v1/projects/simmer-growth/experiments/{exp2['id']}/evaluate",
        json={"auto_record_memory": True},
    )
    assert ev2.status_code == 200
    assert ev2.json()["experiment"]["status"] == "won"
    assert ev2.json()["memory"]["memory_type"] == "winning_playbook"

    # Verify agent-context now carries both winning_playbook AND anti_patterns!
    ctx2 = client.get("/api/v1/projects/simmer-growth/agent-context").json()
    assert len(ctx2["winning_playbook"]) == 1
    assert len(ctx2["anti_patterns"]) == 1

    # 8. Specialized agent direct dispatch
    disp = client.post(
        "/api/v1/projects/simmer-growth/agents/dispatch",
        json={"role": "strategist", "focus": "复盘本周实验并规划下周对比实验"},
    )
    assert disp.status_code == 201
    assert disp.json()["choice"] == "agent:strategist"
    assert disp.json()["dispatch_status"] == "queued"

    # 9. Server-side dedup: re-dispatching same in-flight role reuses existing queued action
    disp2 = client.post(
        "/api/v1/projects/simmer-growth/agents/dispatch",
        json={"role": "strategist", "focus": "重复派发测试"},
    )
    assert disp2.status_code == 201
    assert disp2.json()["action_id"] == disp.json()["action_id"]


def test_critic_regression_guards_and_sqlite_nonempty_migration():
    from sqlalchemy import create_engine, inspect, text
    from app.database import init_db
    from app.models import MetricSnapshot
    from app.services.collector import collect_project_metrics

    # 1. Non-empty SQLite legacy DB migration must not crash on feedback_entries.updated_at
    eng = create_engine("sqlite:///:memory:")
    with eng.begin() as conn:
        conn.execute(
            text(
                "CREATE TABLE feedback_entries (id INTEGER PRIMARY KEY, project_id INTEGER, "
                "category VARCHAR(32), source VARCHAR(80), content TEXT, source_url VARCHAR(300), "
                "status VARCHAR(24), created_at DATETIME)"
            )
        )
        conn.execute(
            text(
                "INSERT INTO feedback_entries (project_id, category, source, content, source_url, status, created_at) "
                "VALUES (1, 'bug', 'v2ex', 'legacy row', '', 'open', '2026-12-01 00:00:00')"
            )
        )
    init_db(eng)
    insp = inspect(eng)
    assert "updated_at" in {c["name"] for c in insp.get_columns("feedback_entries")}
    with eng.connect() as conn:
        val = conn.execute(text("SELECT updated_at FROM feedback_entries WHERE id = 1")).scalar()
        assert val is not None

    # 2. list_metrics returns the NEWEST `limit` snapshots in chronological order (not oldest!)
    client = _make_client()
    client.post(
        "/api/v1/projects",
        json={"slug": "guard-proj", "name": "GuardProj", "repo": "cone387/GuardProj"},
    )
    for i in range(1, 8):
        client.post("/api/v1/projects/guard-proj/metrics", json={"registered_users": i * 10})
    recent_3 = client.get("/api/v1/projects/guard-proj/metrics?limit=3").json()
    assert [m["registered_users"] for m in recent_3] == [50, 60, 70]

    # 3. Cooldown-locked channel must NOT appear in agent-context.ready_channels
    client.post(
        "/api/v1/projects/guard-proj/channels/v2ex/publish",
        json={"post_url": "https://www.v2ex.com/t/777777", "title": "首发"},
    )
    ctx = client.get("/api/v1/projects/guard-proj/agent-context").json()
    assert "v2ex" not in [c["channel_key"] for c in ctx["ready_channels"]]
    assert len(ctx["recent_posts"]) == 1

    # 4. Experiment lifecycle guards: double-start returns 409; re-eval updates StrategyMemory
    exp = client.post(
        "/api/v1/projects/guard-proj/experiments",
        json={
            "title": "Test Guard",
            "agent_role": "cro",
            "strategy_tag": "onboarding",
            "hypothesis": "Improve activation",
            "target_metric": "registered_users",
            "target_value": 100,
            "observation_days": 5,
            "start_now": True,
            "dispatch_agent": False,
        },
    ).json()
    dup_start = client.post(f"/api/v1/projects/guard-proj/experiments/{exp['id']}/start")
    assert dup_start.status_code == 409

    # First eval -> lost (70 < 100) creates anti_pattern
    ev_lost = client.post(f"/api/v1/projects/guard-proj/experiments/{exp['id']}/evaluate").json()
    assert ev_lost["experiment"]["status"] == "lost"
    assert ev_lost["memory"]["memory_type"] == "anti_pattern"

    # Correct verdict -> won (120 >= 100) must update existing memory to winning_playbook (no contradiction!)
    ev_won = client.post(
        f"/api/v1/projects/guard-proj/experiments/{exp['id']}/evaluate",
        json={"actual_value": 120, "auto_record_memory": True},
    ).json()
    assert ev_won["experiment"]["status"] == "won"
    assert ev_won["memory"]["memory_type"] == "winning_playbook"
    mems = client.get("/api/v1/projects/guard-proj/memories").json()
    assert len(mems) == 1 and mems[0]["memory_type"] == "winning_playbook"

    # 5. Carry-forward protection when collector runs without adapter/GitHub access
    prev = MetricSnapshot(
        project_id=1,
        stars=42,
        forks=5,
        open_issues=2,
        open_prs=1,
        license_spdx="MIT",
        registered_users=88,
        wau=33,
        activated_users=55,
    )
    collected = collect_project_metrics("", "", {}, slug="guard-proj", previous_snapshot=prev)
    assert collected["stars"] == 42
    assert collected["registered_users"] == 88
    assert collected["wau"] == 33

    # 6. Carry-forward protection on configured adapter missing DSN or broken custom_metrics_url
    missing_dsn = collect_project_metrics(
        "",
        "",
        {"product_adapter": "simmer_pg"},
        slug="no-dsn-proj",
        previous_snapshot=prev,
    )
    assert missing_dsn["registered_users"] == 88
    assert missing_dsn["extra_metrics"].get("product_adapter_error") == "simmer_pg:dsn_missing"

    bad_custom = collect_project_metrics(
        "",
        "",
        {"custom_metrics_url": "ftp://invalid.local/metrics"},
        slug="bad-custom-proj",
        previous_snapshot=prev,
    )
    assert bad_custom["registered_users"] == 88


def test_anti_loop_rate_limit_requeue_guards_and_stale_reaper(monkeypatch):
    from datetime import datetime, timedelta, timezone
    from app.config import settings
    from app.database import get_db
    from app.main import app
    from app.models import ApprovalAction
    from app.services.experiment_engine import MAX_AUTO_AGENT_DISPATCHES_PER_HOUR, reap_stale_running_actions

    client = _make_client()
    monkeypatch.setattr(settings, "beacon_api_token", "loop-test-token")
    hdr = {"Authorization": "Bearer loop-test-token"}

    client.post(
        "/api/v1/projects",
        json={"slug": "loop-proj", "name": "LoopProj", "repo": "cone387/LoopProj"},
        headers=hdr,
    )

    # 1. Automated api_token callers trigger anti-loop 429 cap after MAX_AUTO_AGENT_DISPATCHES_PER_HOUR
    for i in range(MAX_AUTO_AGENT_DISPATCHES_PER_HOUR):
        r = client.post(
            "/api/v1/projects/loop-proj/agents/dispatch",
            json={"role": "analyst", "experiment_code": f"EXP-{i + 1}"},
            headers=hdr,
        )
        assert r.status_code == 201
        assert r.json()["resolved_via"] == "api"

    blocked = client.post(
        "/api/v1/projects/loop-proj/agents/dispatch",
        json={"role": "strategist", "experiment_code": "EXP-99"},
        headers=hdr,
    )
    assert blocked.status_code == 429

    # 2. Requeue guards: running action and deferred proposal both rejected with 409
    first_id = client.get("/api/v1/actions/dispatch-queue?project_slug=loop-proj", headers=hdr).json()[0]["action_id"]
    c = client.post(f"/api/v1/actions/{first_id}/claim", json={"runner_id": "test-runner"}, headers=hdr)
    assert c.status_code == 200
    rq_running = client.post(f"/api/v1/actions/{first_id}/requeue", headers=hdr)
    assert rq_running.status_code == 409

    # Create and defer a proposal -> requeue must return 409
    client.post(
        "/api/v1/projects/loop-proj/actions",
        json={
            "action_id": "prop-defer-1",
            "kind": "approve_proposal",
            "target_code": "E9",
            "title": "Defer test",
            "send_feishu_card": False,
            "also_remind": False,
        },
        headers=hdr,
    )
    client.post(
        "/api/v1/actions/prop-defer-1/resolve",
        json={"choice": "defer", "choice_label": "暂缓", "resolved_via": "web_ui"},
        headers=hdr,
    )
    rq_deferred = client.post("/api/v1/actions/prop-defer-1/requeue", headers=hdr)
    assert rq_deferred.status_code == 409

    # 3. Stale running action reaper recovers crashed >45m sessions
    db_gen = app.dependency_overrides[get_db]()
    db = next(db_gen)
    try:
        row = db.query(ApprovalAction).filter(ApprovalAction.action_id == first_id).one()
        row.dispatched_at = datetime.now(timezone.utc) - timedelta(minutes=60)
        db.commit()
        reaped = reap_stale_running_actions(db, timeout_minutes=45)
        assert reaped == 1
        db.refresh(row)
        assert row.dispatch_status == "failed"
    finally:
        db.close()

    # 4. Public /health must not leak raw last_error fields
    health = client.get("/api/v1/health").json()
    assert "last_error" not in health["feishu_bridge"]
    assert "last_error" not in health["scheduler"]
    assert "has_error" in health["feishu_bridge"]
    assert "has_error" in health["scheduler"]


def test_round3_security_traversal_eval_cap_and_state_guards(monkeypatch, tmp_path):
    from datetime import datetime, timedelta, timezone
    import pytest
    from fastapi import HTTPException
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool

    from app.config import settings
    from app.database import Base
    from app.main import _resolve_spa_asset
    from app.models import ApprovalAction, GrowthExperiment, MetricSnapshot, Project
    from app.services import scheduler as sched_mod
    from app.services.collector import collect_project_metrics

    # 1. P0 regression: SPA static asset resolver must block path traversal, absolute paths, and symlink escape
    dist_dir = tmp_path / "dist"
    dist_dir.mkdir()
    (dist_dir / "index.html").write_text("<html>ok</html>", encoding="utf-8")
    (dist_dir / "favicon.svg").write_text("<svg/>", encoding="utf-8")
    (tmp_path / ".env").write_text("SECRET=should-never-leak", encoding="utf-8")

    assert _resolve_spa_asset(dist_dir.resolve(), "favicon.svg") == (dist_dir / "favicon.svg").resolve()
    assert _resolve_spa_asset(dist_dir.resolve(), "projects/simmer") is None
    for evil in ("../.env", "../../.env", "/etc/passwd", "\\windows\\win.ini", "a/../../.env", "foo\x00bar"):
        with pytest.raises(HTTPException) as exc_info:
            _resolve_spa_asset(dist_dir.resolve(), evil)
        assert exc_info.value.status_code == 404

    # Live HTTP route check when frontend/dist exists
    client = _make_client()
    for path in ("/..%2f..%2f.env", "/%2fetc/passwd", "/..%2f..%2fREADME.md"):
        r = client.get(path)
        assert r.status_code == 404

    # 2. P1 regression: run_experiment_eval_tick must enforce retry cooldown and max auto-eval cap
    eng = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool, future=True)
    Base.metadata.create_all(bind=eng)
    TestSess = sessionmaker(bind=eng, autoflush=False, autocommit=False, expire_on_commit=False)
    monkeypatch.setattr(sched_mod, "SessionLocal", TestSess)

    with TestSess() as db:
        proj = Project(slug="cap-proj", name="CapProj", repo="cone387/CapProj", is_active=True)
        db.add(proj)
        db.flush()
        db.add(MetricSnapshot(project_id=proj.id, registered_users=10))
        exp = GrowthExperiment(
            project_id=proj.id,
            code="EXP-1",
            title="Due Experiment",
            agent_role="content",
            strategy_tag="hook",
            hypothesis="h",
            target_metric="registered_users",
            baseline_value=5.0,
            target_value=15.0,
            observation_days=3,
            status="running",
            started_at=datetime.now(timezone.utc) - timedelta(days=4),
            evaluate_at=datetime.now(timezone.utc) - timedelta(hours=1),
        )
        db.add(exp)
        db.commit()

    scheduler = sched_mod.BeaconScheduler()
    # First tick dispatches Attempt #1
    assert scheduler.run_experiment_eval_tick() == 1
    # Simulate Attempt #1 finishing WITHOUT calling /evaluate (stuck in 'evaluating')
    with TestSess() as db:
        act1 = db.query(ApprovalAction).filter(ApprovalAction.target_code == "EXP-1").one()
        act1.dispatch_status = "failed"
        act1.completed_at = datetime.now(timezone.utc)
        db.commit()
    # Immediate re-tick must be blocked by retry cooldown (6h)
    assert scheduler.run_experiment_eval_tick() == 0
    # After retry cooldown passes -> Attempt #2 dispatches
    with TestSess() as db:
        act1 = db.query(ApprovalAction).filter(ApprovalAction.target_code == "EXP-1").one()
        act1.completed_at = datetime.now(timezone.utc) - timedelta(hours=sched_mod.EVAL_RETRY_COOLDOWN_HOURS + 1)
        db.commit()
    assert scheduler.run_experiment_eval_tick() == 1
    # Finish Attempt #2 and fast-forward past cooldown -> MUST NOT dispatch Attempt #3 (capped at 2!)
    with TestSess() as db:
        for a in db.query(ApprovalAction).filter(ApprovalAction.target_code == "EXP-1").all():
            a.dispatch_status = "done"
            a.completed_at = datetime.now(timezone.utc) - timedelta(hours=24)
        db.commit()
    assert scheduler.run_experiment_eval_tick() == 0

    # 3. P2 regressions: non-ASCII API token -> 401 (no 500), complete_action guard, PATCH status guard, carry-forward
    monkeypatch.setattr(settings, "beacon_api_token", "ascii-token")
    bad_utf8 = client.get("/api/v1/projects", headers={b"X-Beacon-Token": b"\xc3\xa9\xff"})
    assert bad_utf8.status_code == 401

    hdr = {"Authorization": "Bearer ascii-token"}
    client.post(
        "/api/v1/projects",
        json={"slug": "state-proj", "name": "StateProj", "repo": "cone387/StateProj"},
        headers=hdr,
    )
    trig = client.post(
        "/api/v1/projects/state-proj/trigger",
        json={"mode": "pulse"},
        headers=hdr,
    )
    assert trig.status_code == 201
    assert trig.json()["resolved_via"] == "api"
    aid = trig.json()["action_id"]
    # Completing a queued (non-running) action must return 409
    premature = client.post(
        f"/api/v1/actions/{aid}/complete",
        json={"success": True, "result": "should fail", "notify": False},
        headers=hdr,
    )
    assert premature.status_code == 409

    # PATCH /experiments/{id} blocks bypassing /evaluate (status='won' -> 409) but allows status='cancelled'
    exp_r = client.post(
        "/api/v1/projects/state-proj/experiments",
        json={"title": "E", "hypothesis": "H", "target_metric": "registered_users", "target_value": 5},
        headers=hdr,
    )
    exp_id = exp_r.json()["id"]
    bypass = client.patch(
        f"/api/v1/projects/state-proj/experiments/{exp_id}",
        json={"status": "won"},
        headers=hdr,
    )
    assert bypass.status_code == 409
    cancel = client.patch(
        f"/api/v1/projects/state-proj/experiments/{exp_id}",
        json={"status": "cancelled"},
        headers=hdr,
    )
    assert cancel.status_code == 200
    assert cancel.json()["status"] == "cancelled"

    # Carry-forward preserves manual new_users_24h/7d AND biz_* extras
    prev = MetricSnapshot(
        project_id=1,
        registered_users=25,
        new_users_24h=3,
        new_users_7d=9,
        extra_metrics={"biz_注册工作空间": 25, "gh_unique_visitors_14d": 77},
    )
    cf_manual = collect_project_metrics("", "", {}, slug="state-proj", previous_snapshot=prev)
    assert cf_manual["_exact_24h"] is True
    assert cf_manual["_exact_7d"] is True
    assert cf_manual["new_users_24h"] == 3
    cf_adapter_fail = collect_project_metrics("", "", {"product_adapter": "simmer_pg"}, slug="no-dsn-2", previous_snapshot=prev)
    assert cf_adapter_fail["extra_metrics"].get("biz_注册工作空间") == 25


def test_auto_plan_empty_pool_and_proposal_review_edit_reject(monkeypatch):
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool

    from app.database import Base
    from app.models import ApprovalAction, GrowthExperiment, MetricSnapshot, Project
    from app.services import scheduler as sched_mod

    # 1. Auto-plan tick dispatches Strategist once when experiment pool is empty, respects 24h cooldown, skips non-empty
    eng = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool, future=True)
    Base.metadata.create_all(bind=eng)
    TestSess = sessionmaker(bind=eng, autoflush=False, autocommit=False, expire_on_commit=False)
    monkeypatch.setattr(sched_mod, "SessionLocal", TestSess)

    with TestSess() as db:
        proj = Project(slug="auto-proj", name="AutoProj", repo="cone387/AutoProj", is_active=True)
        db.add(proj)
        db.flush()
        db.add(MetricSnapshot(project_id=proj.id, registered_users=4, wau=2))
        db.commit()

    scheduler = sched_mod.BeaconScheduler()
    assert scheduler.run_auto_plan_tick() == 1
    # Mark action done -> still blocked by 24h cooldown
    with TestSess() as db:
        a = db.query(ApprovalAction).filter(ApprovalAction.target_code == "AUTO-PLAN").one()
        assert a.choice == "agent:strategist"
        assert a.resolved_via == "scheduler"
        a.dispatch_status = "done"
        db.commit()
    assert scheduler.run_auto_plan_tick() == 0

    # If a proposed experiment exists -> auto-plan must skip even without cooldown
    with TestSess() as db:
        proj = db.query(Project).filter(Project.slug == "auto-proj").one()
        db.query(ApprovalAction).delete()
        db.add(
            GrowthExperiment(
                project_id=proj.id,
                code="EXP-1",
                title="AI Draft",
                agent_role="content",
                strategy_tag="hook_a",
                hypothesis="Test hook A",
                target_metric="registered_users",
                baseline_value=4.0,
                target_value=10.0,
                observation_days=7,
                status="proposed",
            )
        )
        db.commit()
    assert scheduler.run_auto_plan_tick() == 0

    # 2. Human review flow via API: edit proposed experiment, switch target_metric refreshes baseline, reject with reason
    client = _make_client()
    client.post("/api/v1/projects", json={"slug": "rev-proj", "name": "RevProj", "repo": "cone387/RevProj"})
    client.post("/api/v1/projects/rev-proj/metrics", json={"registered_users": 4, "wau": 2, "stars": 12})
    created = client.post(
        "/api/v1/projects/rev-proj/experiments",
        json={
            "title": "AI 规划草案",
            "agent_role": "content",
            "strategy_tag": "angle_a",
            "hypothesis": "原始假设",
            "execution_plan": "原始方案",
            "target_metric": "registered_users",
            "target_value": 10,
            "observation_days": 7,
            "start_now": False,
        },
    )
    assert created.status_code == 201
    exp = created.json()
    assert exp["status"] == "proposed"
    assert exp["baseline_value"] == 4.0

    # Edit draft + switch target_metric to wau -> baseline auto-refreshes to 2.0
    edited = client.patch(
        f"/api/v1/projects/rev-proj/experiments/{exp['id']}",
        json={
            "title": "修改后的方案标题",
            "execution_plan": "改发即刻与小红书双切口",
            "target_metric": "wau",
            "target_value": 6,
            "observation_days": 5,
        },
    )
    assert edited.status_code == 200
    assert edited.json()["title"] == "修改后的方案标题"
    assert edited.json()["baseline_value"] == 2.0
    assert edited.json()["target_value"] == 6.0

    # Blank title rejected with 422
    blank = client.patch(f"/api/v1/projects/rev-proj/experiments/{exp['id']}", json={"title": "   "})
    assert blank.status_code == 422

    # Reject proposal with reason -> status becomes cancelled & verdict_summary preserved in agent-context
    rejected = client.patch(
        f"/api/v1/projects/rev-proj/experiments/{exp['id']}",
        json={"status": "cancelled", "verdict_summary": "暂不做此渠道，优先聚焦即刻"},
    )
    assert rejected.status_code == 200
    assert rejected.json()["status"] == "cancelled"
    assert "聚焦即刻" in rejected.json()["verdict_summary"]
    ctx = client.get("/api/v1/projects/rev-proj/agent-context").json()
    assert any(e["status"] == "cancelled" and "聚焦即刻" in e["verdict_summary"] for e in ctx["experiments"])







