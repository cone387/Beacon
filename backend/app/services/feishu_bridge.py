from __future__ import annotations

import logging
import threading
from typing import Any

import lark_oapi as lark
from lark_oapi.event.callback.model.p2_card_action_trigger import (
    P2CardActionTrigger,
    P2CardActionTriggerResponse,
)
from sqlalchemy import select

from ..config import settings
from ..database import SessionLocal
from ..models import ApprovalAction
from .action_executor import resolve_action_in_db

logger = logging.getLogger("beacon.feishu_bridge")


class FeishuBridgeManager:
    def __init__(self) -> None:
        self.running = False
        self.connected_app_id = ""
        self.last_error = ""
        self._thread: threading.Thread | None = None

    def _build_resolved_card(self, title: str, summary: str, status_line: str, action_id: str) -> dict[str, Any]:
        return {
            "config": {"wide_screen_mode": True, "update_multi": True},
            "header": {
                "template": "green",
                "title": {"tag": "plain_text", "content": f"✅ 已处理 · {title}"},
            },
            "elements": [
                {"tag": "markdown", "content": summary or title},
                {"tag": "hr"},
                {"tag": "markdown", "content": status_line},
                {"tag": "note", "elements": [{"tag": "plain_text", "content": f"Beacon · Action ID: {action_id}"}]},
            ],
        }

    def _on_card_action(self, data: P2CardActionTrigger) -> P2CardActionTriggerResponse:
        action_obj = data.event.action if data.event else None
        val = (action_obj.value if action_obj and isinstance(action_obj.value, dict) else {}) or {}

        action_id = str(val.get("action_id") or "")
        choice = str(val.get("choice") or "ok")
        choice_label = str(val.get("choice_label") or choice)
        title = str(val.get("title") or "Beacon 审批")
        extra = val.get("extra") if isinstance(val.get("extra"), dict) else {}

        db = SessionLocal()
        try:
            record = db.scalar(select(ApprovalAction).where(ApprovalAction.action_id == action_id))
            if record is None:
                card = self._build_resolved_card(title, "", f"**未在 Beacon 账本中找到** `{action_id}`。", action_id)
                return P2CardActionTriggerResponse(
                    {
                        "toast": {"type": "warning", "content": "未找到对应审批记录"},
                        "card": {"type": "raw", "data": card},
                    }
                )

            if record.status == "resolved":
                card = self._build_resolved_card(
                    record.title,
                    record.summary,
                    f"**此前已处理**：{record.choice_label}（渠道：{record.resolved_via}）",
                    action_id,
                )
                return P2CardActionTriggerResponse(
                    {
                        "toast": {"type": "info", "content": "该审批已完成，无需重复点击"},
                        "card": {"type": "raw", "data": card},
                    }
                )

            updated = resolve_action_in_db(
                db,
                record,
                choice=choice,
                choice_label=choice_label,
                resolved_via="feishu_card",
                extra=extra,
                trigger_side_effects=True,
            )
            if updated.dispatch_status == "queued":
                dispatch_hint = "已进入本机执行队列，Runner 将在 1 分钟内自动接单并在完成后推送回执。"
            elif updated.dispatch_status == "running":
                dispatch_hint = "Beacon 服务端正在自动执行，完成后将推送回执。"
            else:
                dispatch_hint = updated.execution_result or "已同步写入 Beacon 看板。"
            card = self._build_resolved_card(
                record.title,
                record.summary,
                f"**你的决定**：{choice_label}\n**执行状态**：{dispatch_hint}",
                action_id,
            )
            return P2CardActionTriggerResponse(
                {
                    "toast": {"type": "success", "content": f"已放行：{choice_label}"},
                    "card": {"type": "raw", "data": card},
                }
            )
        finally:
            db.close()

    def start_background(self) -> None:
        if not settings.beacon_enable_feishu_bridge:
            logger.info("Feishu bridge disabled by BEACON_ENABLE_FEISHU_BRIDGE=false")
            return
        cfg = settings.resolved_notify_config()
        app_id, app_secret = cfg["feishu_app_id"], cfg["feishu_app_secret"]
        if not app_id or not app_secret:
            self.last_error = "未配置飞书应用凭证，桥接未启动"
            logger.warning(self.last_error)
            return

        def _worker() -> None:
            try:
                self.running = True
                self.connected_app_id = app_id
                handler = (
                    lark.EventDispatcherHandler.builder("", "")
                    .register_p2_card_action_trigger(self._on_card_action)
                    .build()
                )
                client = lark.ws.Client(app_id, app_secret, event_handler=handler, log_level=lark.LogLevel.INFO)
                logger.info("Starting Beacon unified Feishu long-connection bridge...")
                client.start()
            except Exception as exc:
                self.running = False
                self.last_error = str(exc)
                logger.exception("Feishu bridge crashed: %s", exc)

        self._thread = threading.Thread(target=_worker, name="beacon-feishu-bridge", daemon=True)
        self._thread.start()


feishu_bridge = FeishuBridgeManager()
