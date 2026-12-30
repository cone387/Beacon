from __future__ import annotations

import base64
import hashlib
import hmac
import json
import time
from typing import Any
from urllib.parse import quote_plus

import httpx
from sqlalchemy.orm import Session

from ..config import settings
from ..database import SessionLocal
from ..models import NotificationSetting


def get_or_create_notification_settings(db: Session) -> NotificationSetting:
    row = db.get(NotificationSetting, 1)
    if row is None:
        row = NotificationSetting(id=1)
        db.add(row)
        db.commit()
        db.refresh(row)
    return row


def get_effective_toggles(db: Session | None = None) -> dict[str, bool]:
    defaults = {
        "feishu_enabled": True,
        "bark_enabled": True,
        "dingtalk_enabled": True,
        "notify_on_action_created": True,
        "notify_on_action_completed": True,
    }
    if db is not None:
        try:
            row = get_or_create_notification_settings(db)
            return {
                "feishu_enabled": bool(row.feishu_enabled),
                "bark_enabled": bool(row.bark_enabled),
                "dingtalk_enabled": bool(row.dingtalk_enabled),
                "notify_on_action_created": bool(row.notify_on_action_created),
                "notify_on_action_completed": bool(row.notify_on_action_completed),
            }
        except Exception:
            return defaults
    session = SessionLocal()
    try:
        row = session.get(NotificationSetting, 1)
        if row is None:
            return defaults
        return {
            "feishu_enabled": bool(row.feishu_enabled),
            "bark_enabled": bool(row.bark_enabled),
            "dingtalk_enabled": bool(row.dingtalk_enabled),
            "notify_on_action_created": bool(row.notify_on_action_created),
            "notify_on_action_completed": bool(row.notify_on_action_completed),
        }
    except Exception:
        return defaults
    finally:
        session.close()


def get_channel_readiness() -> dict[str, bool]:
    cfg = settings.resolved_notify_config()
    return {
        "feishu_configured": bool(cfg["feishu_app_id"] and cfg["feishu_app_secret"]),
        "bark_configured": bool(cfg["bark_device_key"]),
        "dingtalk_configured": bool(
            cfg["dingtalk_webhook_url"]
            or (cfg["dingtalk_client_id"] and cfg["dingtalk_client_secret"] and cfg["dingtalk_agent_id"])
        ),
    }


def _redact(text: str, secrets: list[str]) -> str:
    out = text
    for s in secrets:
        if s and len(s) >= 8:
            out = out.replace(s, "***REDACTED***")
    return out


def _get_feishu_tenant_token(client: httpx.Client, app_id: str, app_secret: str) -> str:
    res = client.post(
        "https://open.feishu.cn/open-apis/auth/v3/tenant_access_token/internal",
        json={"app_id": app_id, "app_secret": app_secret},
    )
    data = res.json()
    if res.status_code != 200 or data.get("code") != 0 or not data.get("tenant_access_token"):
        raise RuntimeError(f"飞书获取 tenant_access_token 失败: {data.get('msg', res.status_code)}")
    return str(data["tenant_access_token"])


def _resolve_feishu_recipient(client: httpx.Client, token: str, cfg: dict[str, str]) -> tuple[str, str]:
    if cfg["feishu_chat_id"]:
        return "chat_id", cfg["feishu_chat_id"]
    if cfg["feishu_open_id"]:
        return "open_id", cfg["feishu_open_id"]

    body: dict[str, Any] = {}
    if cfg["mobile"]:
        body["mobiles"] = [cfg["mobile"]]
    if cfg["email"]:
        body["emails"] = [cfg["email"]]
    if not body:
        raise RuntimeError("未配置 FEISHU_OPEN_ID / FEISHU_CHAT_ID 或手机号/邮箱")

    res = client.post(
        "https://open.feishu.cn/open-apis/contact/v3/users/batch_get_id?user_id_type=open_id",
        headers={"Authorization": f"Bearer {token}"},
        json=body,
    )
    data = res.json()
    for user in data.get("data", {}).get("user_list", []):
        if user.get("user_id"):
            return "open_id", str(user["user_id"])
    raise RuntimeError(f"飞书查找接收人失败: {data.get('msg', 'empty user_list')}")


def build_interactive_card(
    *,
    action_id: str,
    project_slug: str,
    project_name: str,
    kind: str,
    target_code: str,
    title: str,
    summary: str,
    detail: str,
    reference_url: str,
    buttons: list[dict[str, Any]],
) -> dict[str, Any]:
    elements: list[dict[str, Any]] = []
    if summary:
        elements.append({"tag": "markdown", "content": summary})
    if detail:
        elements.append({"tag": "hr"})
        elements.append({"tag": "markdown", "content": detail})

    if buttons:
        card_actions = []
        for btn in buttons:
            card_actions.append(
                {
                    "tag": "button",
                    "text": {"tag": "plain_text", "content": btn["label"]},
                    "type": btn.get("type", "default"),
                    "value": {
                        "action_id": action_id,
                        "project_slug": project_slug,
                        "kind": kind,
                        "target_code": target_code,
                        "choice": btn["choice"],
                        "choice_label": btn["label"],
                        "title": title,
                        "extra": btn.get("extra", {}),
                    },
                }
            )
        elements.append({"tag": "action", "actions": card_actions})

    note = f"Beacon · {project_name} ({project_slug}) · Action ID: {action_id}"
    if reference_url:
        note = f"链接: {reference_url} · {note}"
    elements.append({"tag": "note", "elements": [{"tag": "plain_text", "content": note}]})

    return {
        "config": {"wide_screen_mode": True, "update_multi": True},
        "header": {
            "template": "blue",
            "title": {"tag": "plain_text", "content": f"[{project_name}] {title}"},
        },
        "elements": elements,
    }


def send_feishu_card(
    *,
    action_id: str,
    project_slug: str,
    project_name: str,
    kind: str,
    target_code: str,
    title: str,
    summary: str,
    detail: str = "",
    reference_url: str = "",
    buttons: list[dict[str, Any]] | None = None,
    db: Session | None = None,
    ignore_toggle: bool = False,
) -> dict[str, Any]:
    if not ignore_toggle and not get_effective_toggles(db).get("feishu_enabled", True):
        return {"ok": False, "status": "disabled", "reason": "飞书通知开关已关闭"}

    cfg = settings.resolved_notify_config()
    if not cfg["feishu_app_id"] or not cfg["feishu_app_secret"]:
        return {"ok": False, "status": "skipped", "reason": "未配置飞书应用凭证"}

    card = build_interactive_card(
        action_id=action_id,
        project_slug=project_slug,
        project_name=project_name,
        kind=kind,
        target_code=target_code,
        title=title,
        summary=summary,
        detail=detail,
        reference_url=reference_url,
        buttons=buttons or [],
    )
    with httpx.Client(timeout=12.0) as client:
        token = _get_feishu_tenant_token(client, cfg["feishu_app_id"], cfg["feishu_app_secret"])
        receive_id_type, receive_id = _resolve_feishu_recipient(client, token, cfg)
        res = client.post(
            f"https://open.feishu.cn/open-apis/im/v1/messages?receive_id_type={receive_id_type}",
            headers={"Authorization": f"Bearer {token}"},
            json={
                "receive_id": receive_id,
                "msg_type": "interactive",
                "content": json.dumps(card, ensure_ascii=False),
            },
        )
        data = res.json()
        if res.status_code == 200 and data.get("code") == 0:
            return {"ok": True, "status": "sent", "message_id": data.get("data", {}).get("message_id", "")}
        return {"ok": False, "status": "failed", "reason": str(data.get("msg", res.status_code))}


def send_feishu_text(
    title: str,
    body: str,
    url: str = "",
    *,
    db: Session | None = None,
    ignore_toggle: bool = False,
) -> dict[str, Any]:
    if not ignore_toggle and not get_effective_toggles(db).get("feishu_enabled", True):
        return {"channel": "feishu", "status": "disabled", "detail": "飞书通知开关已关闭"}

    cfg = settings.resolved_notify_config()
    if not cfg["feishu_app_id"] or not cfg["feishu_app_secret"]:
        return {"channel": "feishu", "status": "skipped", "detail": "未配置飞书应用凭证"}

    text = f"{title}\n\n{body}" + (f"\n\n{url}" if url else "")
    try:
        with httpx.Client(timeout=12.0) as client:
            token = _get_feishu_tenant_token(client, cfg["feishu_app_id"], cfg["feishu_app_secret"])
            receive_id_type, receive_id = _resolve_feishu_recipient(client, token, cfg)
            res = client.post(
                f"https://open.feishu.cn/open-apis/im/v1/messages?receive_id_type={receive_id_type}",
                headers={"Authorization": f"Bearer {token}"},
                json={
                    "receive_id": receive_id,
                    "msg_type": "text",
                    "content": json.dumps({"text": text}, ensure_ascii=False),
                },
            )
            data = res.json()
            if res.status_code == 200 and data.get("code") == 0:
                return {"channel": "feishu", "status": "sent", "detail": data.get("data", {}).get("message_id", "")}
            return {"channel": "feishu", "status": "failed", "detail": str(data.get("msg", res.status_code))}
    except Exception as exc:
        return {"channel": "feishu", "status": "failed", "detail": str(exc)}


def send_reminders(
    title: str,
    body: str,
    url: str = "",
    *,
    channels: list[str] | None = None,
    db: Session | None = None,
    ignore_toggle: bool = False,
) -> list[dict[str, Any]]:
    """向 Bark 与钉钉发送只读强提醒备份（与飞书交互卡片互补），遵循通知渠道开关。"""
    cfg = settings.resolved_notify_config()
    toggles = get_effective_toggles(db)
    wanted = {c.lower() for c in channels} if channels else {"bark", "dingtalk"}
    secrets = [cfg["bark_device_key"], cfg["dingtalk_client_secret"], cfg["dingtalk_webhook_secret"]]
    results: list[dict[str, Any]] = []

    with httpx.Client(timeout=12.0) as client:
        # 1. Bark
        if "bark" in wanted:
            if not ignore_toggle and not toggles.get("bark_enabled", True):
                results.append({"channel": "bark", "status": "disabled", "detail": "Bark 通知开关已关闭"})
            elif not cfg["bark_device_key"]:
                results.append({"channel": "bark", "status": "skipped", "detail": "未配置 Bark 凭证"})
            else:
                payload: dict[str, Any] = {
                    "device_key": cfg["bark_device_key"],
                    "title": title,
                    "body": body,
                    "group": "Beacon",
                }
                if url:
                    payload["url"] = url
                try:
                    r = client.post(f"{cfg['bark_server_url']}/push", json=payload)
                    d = r.json()
                    ok = r.status_code == 200 and (d.get("code") == 200 or d.get("message") == "success")
                    results.append({"channel": "bark", "status": "sent" if ok else "failed", "detail": _redact(str(d.get("message", "")), secrets)})
                except Exception as exc:
                    results.append({"channel": "bark", "status": "failed", "detail": _redact(str(exc), secrets)})

        # 2. DingTalk (Webhook 优先，其次企业内部应用工作通知)
        if "dingtalk" in wanted:
            if not ignore_toggle and not toggles.get("dingtalk_enabled", True):
                results.append({"channel": "dingtalk", "status": "disabled", "detail": "钉钉通知开关已关闭"})
            elif cfg["dingtalk_webhook_url"]:
                target = cfg["dingtalk_webhook_url"]
                if cfg["dingtalk_webhook_secret"]:
                    ts = str(int(time.time() * 1000))
                    sign = quote_plus(
                        base64.b64encode(
                            hmac.new(
                                cfg["dingtalk_webhook_secret"].encode("utf-8"),
                                f"{ts}\n{cfg['dingtalk_webhook_secret']}".encode("utf-8"),
                                hashlib.sha256,
                            ).digest()
                        )
                    )
                    sep = "&" if "?" in target else "?"
                    target = f"{target}{sep}timestamp={ts}&sign={sign}"
                md = f"### {title}\n\n{body}" + (f"\n\n[查看详情]({url})" if url else "")
                try:
                    r = client.post(target, json={"msgtype": "markdown", "markdown": {"title": title, "text": md}})
                    d = r.json()
                    results.append({"channel": "dingtalk", "status": "sent" if d.get("errcode") == 0 else "failed"})
                except Exception as exc:
                    results.append({"channel": "dingtalk", "status": "failed", "detail": _redact(str(exc), secrets)})
            elif cfg["dingtalk_client_id"] and cfg["dingtalk_client_secret"] and cfg["dingtalk_agent_id"]:
                try:
                    tr = client.post(
                        "https://api.dingtalk.com/v1.0/oauth2/accessToken",
                        json={"appKey": cfg["dingtalk_client_id"], "appSecret": cfg["dingtalk_client_secret"]},
                    )
                    token = tr.json().get("accessToken", "")
                    userid = cfg["dingtalk_user_id"]
                    if token and not userid and cfg["mobile"]:
                        mr = client.post(
                            "https://oapi.dingtalk.com/topapi/v2/user/getbymobile",
                            params={"access_token": token},
                            json={"mobile": cfg["mobile"]},
                        )
                        userid = mr.json().get("result", {}).get("userid", "")
                    if token and userid:
                        md = f"### {title}\n\n{body}" + (f"\n\n[查看详情]({url})" if url else "")
                        sr = client.post(
                            "https://oapi.dingtalk.com/topapi/message/corpconversation/asyncsend_v2",
                            params={"access_token": token},
                            json={
                                "agent_id": int(cfg["dingtalk_agent_id"]),
                                "userid_list": userid,
                                "msg": {"msgtype": "markdown", "markdown": {"title": title, "text": md}},
                            },
                        )
                        results.append({"channel": "dingtalk", "status": "sent" if sr.json().get("errcode") == 0 else "failed"})
                    else:
                        results.append({"channel": "dingtalk", "status": "failed", "detail": "未能获取钉钉接收人 userid"})
                except Exception as exc:
                    results.append({"channel": "dingtalk", "status": "failed", "detail": _redact(str(exc), secrets)})
            else:
                results.append({"channel": "dingtalk", "status": "skipped", "detail": "未配置钉钉凭证"})

    return results
