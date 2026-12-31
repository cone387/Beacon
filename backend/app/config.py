from __future__ import annotations

import json
import os
import re
import secrets
from pathlib import Path
from pydantic_settings import BaseSettings, SettingsConfigDict

ROOT_DIR = Path(__file__).resolve().parents[2]
DEFAULT_DB_PATH = ROOT_DIR / "data" / "beacon.db"
_FALLBACK_SESSION_SECRET = secrets.token_urlsafe(32)


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=str(ROOT_DIR / ".env"),
        env_file_encoding="utf-8",
        extra="ignore",
    )

    beacon_host: str = "0.0.0.0"
    beacon_port: int = 8720
    public_base_url: str = ""
    database_url: str = ""
    beacon_api_token: str = ""
    github_token: str = ""
    beacon_enable_feishu_bridge: bool = False
    beacon_profile_md_path: str = ""
    beacon_auto_collect_enabled: bool = True
    beacon_metric_interval_minutes: int = 360
    beacon_post_check_interval_minutes: int = 60
    beacon_experiment_eval_interval_minutes: int = 120
    beacon_product_db_urls_json: str = ""

    # Authentik / OIDC 统一登录配置（标准环境变量名）
    oidc_issuer: str = ""
    oidc_client_id: str = ""
    oidc_client_secret: str = ""
    oidc_redirect_uri: str = ""
    oidc_allowed_users: str = ""
    session_secret: str = ""
    authentik_api_token: str = ""
    authentik_app_group: str = "beacon-users"
    authentik_auth_flow: str = "beacon-authentication"
    authentik_otp_flow: str = "beacon-otp-login"
    authentik_enroll_flow: str = "beacon-enrollment"
    authentik_recovery_flow: str = "beacon-recovery"

    feishu_app_id: str = ""
    feishu_app_secret: str = ""
    feishu_open_id: str = ""
    feishu_chat_id: str = ""

    bark_server_url: str = "https://api.day.app"
    bark_device_key: str = ""

    dingtalk_webhook_url: str = ""
    dingtalk_webhook_secret: str = ""
    dingtalk_client_id: str = ""
    dingtalk_client_secret: str = ""
    dingtalk_agent_id: str = ""
    dingtalk_user_id: str = ""

    notify_mobile: str = ""
    notify_email: str = ""

    @property
    def effective_database_url(self) -> str:
        if self.database_url.strip():
            return self.database_url.strip()
        DEFAULT_DB_PATH.parent.mkdir(parents=True, exist_ok=True)
        return f"sqlite:///{DEFAULT_DB_PATH.as_posix()}"

    @property
    def oidc_enabled(self) -> bool:
        return bool(self.oidc_issuer.strip() and self.oidc_client_id.strip())

    @property
    def effective_session_secret(self) -> str:
        return self.session_secret.strip() or _FALLBACK_SESSION_SECRET

    @property
    def allowed_user_set(self) -> set[str]:
        return {u.strip().lower() for u in self.oidc_allowed_users.split(",") if u.strip()}

    def resolved_product_db_url(self, slug: str) -> str:
        """安全读取项目专属只读业务库连接串（仅来自环境变量或本地 .env，绝不落 Beacon 数据库或暴露给前端）。"""
        key = re.sub(r"[^a-zA-Z0-9]+", "_", (slug or "").strip()).upper()
        env_name = f"BEACON_PRODUCT_DB_{key}_URL" if key else ""
        if env_name:
            direct = os.environ.get(env_name, "").strip()
            if direct:
                return direct
            env_file = ROOT_DIR / ".env"
            if env_file.is_file():
                try:
                    for raw_line in env_file.read_text(encoding="utf-8").splitlines():
                        line = raw_line.strip()
                        if not line or line.startswith("#") or "=" not in line:
                            continue
                        k, v = line.split("=", 1)
                        if k.strip() == env_name:
                            cleaned = v.strip().strip('"').strip("'")
                            if cleaned:
                                return cleaned
                except Exception:
                    pass
        raw = self.beacon_product_db_urls_json.strip()
        if raw:
            try:
                mapping = json.loads(raw)
                if isinstance(mapping, dict):
                    val = mapping.get(slug) or mapping.get(slug.lower()) or ""
                    if isinstance(val, str) and val.strip():
                        return val.strip()
            except Exception:
                pass
        return ""

    def resolved_notify_config(self) -> dict[str, str]:
        cfg = {
            "feishu_app_id": self.feishu_app_id,
            "feishu_app_secret": self.feishu_app_secret,
            "feishu_open_id": self.feishu_open_id,
            "feishu_chat_id": self.feishu_chat_id,
            "bark_server_url": self.bark_server_url.rstrip("/"),
            "bark_device_key": self.bark_device_key,
            "dingtalk_webhook_url": self.dingtalk_webhook_url,
            "dingtalk_webhook_secret": self.dingtalk_webhook_secret,
            "dingtalk_client_id": self.dingtalk_client_id,
            "dingtalk_client_secret": self.dingtalk_client_secret,
            "dingtalk_agent_id": self.dingtalk_agent_id,
            "dingtalk_user_id": self.dingtalk_user_id,
            "mobile": self.notify_mobile,
            "email": self.notify_email,
        }

        profile_path = Path(self.beacon_profile_md_path) if self.beacon_profile_md_path else None
        if profile_path and profile_path.exists():
            text = profile_path.read_text(encoding="utf-8")

            def pick(pattern: str, flags: int = re.IGNORECASE) -> str:
                m = re.search(pattern, text, flags)
                return m.group(1).strip() if m else ""

            cfg["bark_device_key"] = cfg["bark_device_key"] or pick(r"bark\s+device\s+(?:key|token)[：:]\s*([^\s\r\n]+)")
            cfg["feishu_app_id"] = cfg["feishu_app_id"] or pick(r"APP\s*ID[：:]\s*(cli_[^\s\r\n]+)", 0)
            cfg["feishu_app_secret"] = cfg["feishu_app_secret"] or pick(r"APP\s*Secret[：:]\s*([^\s\r\n]+)", 0)
            cfg["dingtalk_agent_id"] = cfg["dingtalk_agent_id"] or pick(r"AgentId[：:]\s*([^\s\r\n]+)")
            cfg["dingtalk_client_id"] = cfg["dingtalk_client_id"] or pick(r"Client\s*ID[^：:]*[：:]\s*([^\s\r\n]+)")
            cfg["dingtalk_client_secret"] = cfg["dingtalk_client_secret"] or pick(r"Client\s*Secret[^：:]*[：:]\s*([^\s\r\n]+)")
            cfg["mobile"] = cfg["mobile"] or pick(r"主要[：:]\s*(1\d{10})")
            cfg["email"] = cfg["email"] or pick(r"主要[：:]\s*([A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,})")

        return cfg


settings = Settings()
