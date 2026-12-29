from __future__ import annotations

import base64
import hashlib
import logging
import re
import secrets
import time
from dataclasses import dataclass
from typing import Any
from urllib.parse import parse_qs, quote, urlencode, urljoin, urlparse

import httpx

from ..config import settings

logger = logging.getLogger("beacon.headless_auth")

EMAIL_RE = re.compile(r"^[^\s@]+@[^\s@]+\.[^\s@]{2,}$")
OTP_CODE_RE = re.compile(r"^\d{6}$")
MFA_TTL_SEC = 5 * 60
OTP_TTL_SEC = 10 * 60
COOLDOWN_SEC = 60
MAX_HOPS = 8
HTTP_TIMEOUT = 12.0


class HeadlessAuthError(Exception):
    def __init__(self, message: str, status_code: int = 400) -> None:
        super().__init__(message)
        self.message = message
        self.status_code = status_code


class SimpleCookieJar:
    def __init__(self) -> None:
        self._cookies: dict[str, str] = {}

    def ingest(self, headers: httpx.Headers) -> None:
        for raw in headers.get_list("set-cookie"):
            pair = raw.split(";", 1)[0].strip()
            if "=" not in pair:
                continue
            name, val = pair.split("=", 1)
            name = name.strip()
            val = val.strip()
            if not val:
                self._cookies.pop(name, None)
            else:
                self._cookies[name] = val

    def header(self) -> str:
        return "; ".join(f"{k}={v}" for k, v in self._cookies.items())


@dataclass
class _PendingMfa:
    jar: SimpleCookieJar
    executor_url: str
    origin: str
    state: str
    code_verifier: str
    redirect_uri: str
    expires_at: float


@dataclass
class _PendingOtp:
    jar: SimpleCookieJar
    executor_url: str
    origin: str
    stage_component: str
    email: str
    expires_at: float
    password: str = ""


def _require_email(raw: str) -> str:
    email = (raw or "").strip().lower()
    if not EMAIL_RE.match(email):
        raise HeadlessAuthError("请输入正确的邮箱地址。", 400)
    return email


def _translate_error(raw: str) -> str:
    lower = raw.lower()
    if any(k in lower for k in ("failed to authenticate", "invalid password", "unable to log in")):
        return "邮箱或密码不正确。"
    if any(
        k in lower
        for k in (
            "invalid code",
            "invalid token",
            "code is not valid",
            "token is invalid",
            "code does not match",
            "incorrect code",
        )
    ):
        return "验证码不正确或已过期，请重试。"
    if any(k in lower for k in ("already exists", "unique", "already taken")):
        return "该邮箱已被注册，请直接登录或找回密码。"
    if "valid email" in lower:
        return "请输入正确的邮箱地址。"
    if any(k in lower for k in ("do not match", "passwords must match")):
        return "两次输入的密码不一致。"
    if any(k in lower for k in ("too short", "at least", "minimum length")):
        return "密码长度不足，请至少输入 8 位密码。"
    if any(k in lower for k in ("too common", "entirely numeric")):
        return "密码过于简单，请包含字母和数字。"
    if any(k in lower for k in ("inactive", "disabled")):
        return "账号尚未激活或已被停用，请先完成邮箱验证。"
    if any(k in lower for k in ("denied", "access")):
        return "当前账号暂无访问 Beacon 的权限。"
    return raw


def _extract_flow_error(body: dict[str, Any]) -> str | None:
    resp_err = body.get("response_errors")
    if isinstance(resp_err, dict):
        for items in resp_err.values():
            if isinstance(items, list) and items:
                first = items[0]
                if isinstance(first, dict) and first.get("string"):
                    return _translate_error(str(first["string"]))
    detail = body.get("detail")
    if isinstance(detail, str) and detail.strip():
        return _translate_error(detail)
    return None


def _pkce_pair() -> tuple[str, str]:
    verifier = secrets.token_urlsafe(48)
    digest = hashlib.sha256(verifier.encode("ascii")).digest()
    challenge = base64.urlsafe_b64encode(digest).rstrip(b"=").decode("ascii")
    return verifier, challenge


class AuthentikHeadlessService:
    def __init__(self) -> None:
        self._pending_mfa: dict[str, _PendingMfa] = {}
        self._pending_otp: dict[str, _PendingOtp] = {}
        self._pending_reg: dict[str, _PendingOtp] = {}
        self._otp_cooldown: dict[str, float] = {}
        self._reg_cooldown: dict[str, float] = {}
        self._oidc_meta_cache: dict[str, Any] | None = None
        self._oidc_meta_at: float = 0.0

    def _issuer(self) -> str:
        if not settings.oidc_enabled:
            raise HeadlessAuthError("OIDC 认证服务尚未配置。", 503)
        return settings.oidc_issuer.strip().rstrip("/") + "/"

    def _origin(self) -> str:
        parsed = urlparse(self._issuer())
        return f"{parsed.scheme}://{parsed.netloc}"

    def _redirect_uri(self) -> str:
        if settings.oidc_redirect_uri.strip():
            return settings.oidc_redirect_uri.strip()
        if settings.public_base_url.strip():
            return f"{settings.public_base_url.strip().rstrip('/')}/auth/callback"
        raise HeadlessAuthError("OIDC 回调地址未配置。", 503)

    def _cleanup(self) -> None:
        now = time.time()
        for store in (self._pending_mfa, self._pending_otp, self._pending_reg):
            expired = [k for k, v in store.items() if v.expires_at < now]
            for k in expired:
                store.pop(k, None)
        for cool in (self._otp_cooldown, self._reg_cooldown):
            expired = [k for k, ts in cool.items() if ts < now]
            for k in expired:
                cool.pop(k, None)

    def _headers(self, jar: SimpleCookieJar, origin: str, client_ip: str = "", is_json: bool = False) -> dict[str, str]:
        h = {
            "Accept": "application/json",
            "Origin": origin,
            "Referer": f"{origin}/",
        }
        cookie = jar.header()
        if cookie:
            h["Cookie"] = cookie
        if is_json:
            h["Content-Type"] = "application/json"
        if client_ip:
            h["X-Forwarded-For"] = client_ip
            h["X-Real-IP"] = client_ip
        return h

    async def _oidc_metadata(self, client: httpx.AsyncClient) -> dict[str, Any]:
        now = time.time()
        if self._oidc_meta_cache and now - self._oidc_meta_at < 300:
            return self._oidc_meta_cache
        res = await client.get(f"{self._issuer()}.well-known/openid-configuration")
        if res.status_code != 200:
            raise HeadlessAuthError(f"无法读取认证元数据（HTTP {res.status_code}）。", 502)
        self._oidc_meta_cache = res.json()
        self._oidc_meta_at = now
        return self._oidc_meta_cache

    async def _build_authorize_url(self, client: httpx.AsyncClient) -> tuple[str, str, str, str]:
        meta = await self._oidc_metadata(client)
        auth_endpoint = str(meta["authorization_endpoint"])
        state = secrets.token_urlsafe(24)
        verifier, challenge = _pkce_pair()
        redirect_uri = self._redirect_uri()
        qs = urlencode(
            {
                "response_type": "code",
                "client_id": settings.oidc_client_id.strip(),
                "redirect_uri": redirect_uri,
                "scope": "openid email profile",
                "state": state,
                "code_challenge": challenge,
                "code_challenge_method": "S256",
            }
        )
        return f"{auth_endpoint}?{qs}", state, verifier, redirect_uri

    async def _request_flow_json(
        self,
        client: httpx.AsyncClient,
        url: str,
        jar: SimpleCookieJar,
        origin: str,
        *,
        method: str = "GET",
        body: dict[str, Any] | None = None,
        client_ip: str = "",
    ) -> dict[str, Any]:
        """严格遵循避坑 1：自动以 GET 跟随 Authentik 内部 302 /api/v3/flows/executor/ 推进阶段。"""
        current_url = url
        cur_method = method
        cur_body = body

        for _ in range(MAX_HOPS):
            headers = self._headers(jar, origin, client_ip, is_json=(cur_method == "POST"))
            res = await client.request(
                cur_method,
                current_url,
                headers=headers,
                json=cur_body if cur_method == "POST" else None,
                follow_redirects=False,
            )
            jar.ingest(res.headers)

            if 300 <= res.status_code < 400:
                loc = res.headers.get("location")
                if not loc:
                    raise HeadlessAuthError("认证流程跳转缺少目标地址。", 502)
                resolved = urljoin(current_url, loc)
                p = urlparse(resolved)
                if f"{p.scheme}://{p.netloc}" == origin and p.path.startswith("/api/v3/flows/executor/"):
                    current_url = resolved
                    cur_method = "GET"
                    cur_body = None
                    continue
                return {"component": "xak-flow-redirect", "to": loc}

            try:
                data = res.json()
            except Exception as exc:
                raise HeadlessAuthError(f"认证服务返回异常响应（HTTP {res.status_code}）。", 502) from exc

            if res.status_code >= 400:
                msg = _extract_flow_error(data) or f"认证请求失败（HTTP {res.status_code}）。"
                raise HeadlessAuthError(msg, res.status_code if res.status_code in (401, 403) else 400)
            return data

        raise HeadlessAuthError("认证流程步骤过多，请稍后重试。", 502)

    async def _follow_to_oidc_callback(
        self,
        client: httpx.AsyncClient,
        start_location: str,
        jar: SimpleCookieJar,
        origin: str,
        redirect_uri: str,
        client_ip: str = "",
    ) -> str:
        """严格遵循避坑 5：用已认证 CookieJar 静默跟随至 OIDC 回调地址，自动触发应用权限组校验。"""
        current = urljoin(origin + "/", start_location)
        for _ in range(MAX_HOPS):
            if current.startswith(redirect_uri):
                return current
            p = urlparse(current)
            if f"{p.scheme}://{p.netloc}" != origin:
                raise HeadlessAuthError("认证重定向目标异常，请稍后重试。", 502)
            res = await client.get(
                current,
                headers=self._headers(jar, origin, client_ip, is_json=False),
                follow_redirects=False,
            )
            jar.ingest(res.headers)
            if 300 <= res.status_code < 400:
                loc = res.headers.get("location")
                if not loc:
                    break
                current = urljoin(current, loc)
                continue
            if res.status_code == 403:
                raise HeadlessAuthError("当前账号暂无访问 Beacon 的权限。", 403)
            if p.path.startswith("/if/flow/"):
                raise HeadlessAuthError("当前账号需要额外授权或权限验证，请尝试使用高级选项中的浏览器登录。", 403)
            raise HeadlessAuthError(f"认证授权未能完成（HTTP {res.status_code}）。", 502)

        if current.startswith(redirect_uri):
            return current
        raise HeadlessAuthError("登录授权跳转次数过多，请重试。", 502)

    async def _exchange_oidc_callback(
        self,
        client: httpx.AsyncClient,
        callback_url: str,
        expected_state: str,
        code_verifier: str,
        redirect_uri: str,
    ) -> tuple[dict[str, str], str]:
        qs = parse_qs(urlparse(callback_url).query)
        if qs.get("error"):
            err_desc = qs.get("error_description", qs["error"])[0]
            raise HeadlessAuthError(_translate_error(err_desc), 403)
        state = (qs.get("state") or [""])[0]
        code = (qs.get("code") or [""])[0]
        if state != expected_state or not code:
            raise HeadlessAuthError("OIDC 授权回调校验失败，请重试。", 401)

        meta = await self._oidc_metadata(client)
        token_data: dict[str, str] = {
            "grant_type": "authorization_code",
            "code": code,
            "redirect_uri": redirect_uri,
            "client_id": settings.oidc_client_id.strip(),
            "code_verifier": code_verifier,
        }
        if settings.oidc_client_secret.strip():
            token_data["client_secret"] = settings.oidc_client_secret.strip()

        tok_res = await client.post(str(meta["token_endpoint"]), data=token_data)
        if tok_res.status_code != 200:
            raise HeadlessAuthError("无法换取认证令牌，请重试。", 401)
        tokens = tok_res.json()
        access_token = str(tokens.get("access_token") or "")
        id_token = str(tokens.get("id_token") or "")
        if not access_token:
            raise HeadlessAuthError("认证令牌缺少 access_token。", 401)

        ui_res = await client.get(
            str(meta["userinfo_endpoint"]),
            headers={"Authorization": f"Bearer {access_token}", "Accept": "application/json"},
        )
        if ui_res.status_code != 200:
            raise HeadlessAuthError("无法获取用户信息，请重试。", 401)
        info = ui_res.json()

        email = str(info.get("email") or "").strip().lower()
        username = str(info.get("preferred_username") or email or info.get("sub") or "")
        name = str(info.get("name") or username)
        sub = str(info.get("sub") or username)

        allowed = settings.allowed_user_set
        if allowed and username.lower() not in allowed and email not in allowed:
            raise HeadlessAuthError("当前账号不在 Beacon 访问白名单内。", 403)

        return {"sub": sub, "username": username, "email": email, "name": name}, id_token

    async def _silent_oidc_exchange(
        self,
        client: httpx.AsyncClient,
        jar: SimpleCookieJar,
        origin: str,
        client_ip: str = "",
    ) -> tuple[dict[str, str], str]:
        auth_url, state, verifier, redirect_uri = await self._build_authorize_url(client)
        cb_url = await self._follow_to_oidc_callback(client, auth_url, jar, origin, redirect_uri, client_ip)
        return await self._exchange_oidc_callback(client, cb_url, state, verifier, redirect_uri)

    def _is_beacon_only_user(self, target: dict[str, Any]) -> bool:
        app_group = settings.authentik_app_group
        groups_obj = target.get("groups_obj")
        is_protected = target.get("type") in ("service_account", "internal_service_account")
        if target.get("is_superuser") or is_protected:
            return False
        if isinstance(groups_obj, list):
            if any(g.get("is_superuser") for g in groups_obj):
                return False
            if any(g.get("name") != app_group for g in groups_obj):
                return False
            return True
        return not target.get("groups")

    async def _find_authentik_user(self, client: httpx.AsyncClient, email: str) -> dict[str, Any] | None:
        token = settings.authentik_api_token.strip()
        if not token or not settings.oidc_enabled:
            return None
        origin = self._origin()
        res = await client.get(
            f"{origin}/api/v3/core/users/?email={quote(email)}",
            headers={"Authorization": f"Bearer {token}", "Accept": "application/json"},
        )
        if res.status_code != 200:
            return None
        for item in res.json().get("results") or []:
            if (item.get("email") or "").strip().lower() == email or (item.get("username") or "").strip().lower() == email:
                return item
        return None

    async def _cleanup_unverified_orphan(self, client: httpx.AsyncClient, email: str) -> None:
        """避坑 8：自动清理中途放弃注册残留的未激活孤儿账号（严格单应用护栏）。"""
        token = settings.authentik_api_token.strip()
        if not token:
            return
        try:
            target = await self._find_authentik_user(client, email)
            if not target:
                return
            if target.get("is_active") is not False or target.get("last_login") or not self._is_beacon_only_user(target):
                return
            await client.delete(
                f"{self._origin()}/api/v3/core/users/{target['pk']}/",
                headers={"Authorization": f"Bearer {token}", "Accept": "application/json"},
            )
        except Exception:
            logger.debug("orphan cleanup skipped for %s", email)

    async def login_with_password(self, raw_email: str, password: str, client_ip: str = "") -> dict[str, Any]:
        email = _require_email(raw_email)
        if not password:
            raise HeadlessAuthError("请输入密码。", 400)
        origin = self._origin()
        jar = SimpleCookieJar()

        async with httpx.AsyncClient(timeout=HTTP_TIMEOUT) as client:
            auth_url, state, verifier, redirect_uri = await self._build_authorize_url(client)
            init_res = await client.get(
                auth_url,
                headers=self._headers(jar, origin, client_ip),
                follow_redirects=False,
            )
            jar.ingest(init_res.headers)
            if not (300 <= init_res.status_code < 400):
                raise HeadlessAuthError(f"无法连接认证服务（HTTP {init_res.status_code}）。", 502)

            flow_loc = init_res.headers.get("location") or ""
            flow_url = urlparse(urljoin(origin + "/", flow_loc))
            m = re.search(r"/if/flow/([^/]+)/?", flow_url.path)
            flow_slug = m.group(1) if m else settings.authentik_auth_flow
            executor_url = (
                f"{origin}/api/v3/flows/executor/{flow_slug}/?query={quote(flow_url.query, safe='')}"
                if flow_url.query
                else f"{origin}/api/v3/flows/executor/{flow_slug}/"
            )

            initial = await self._request_flow_json(client, executor_url, jar, origin, method="GET", client_ip=client_ip)
            if initial.get("component") != "ak-stage-identification":
                raise HeadlessAuthError("认证流程状态异常，请稍后重试。", 502)

            nxt = await self._request_flow_json(
                client,
                executor_url,
                jar,
                origin,
                method="POST",
                client_ip=client_ip,
                body={"component": "ak-stage-identification", "uid_field": email, "password": password},
            )
            if nxt.get("component") == "ak-stage-password":
                err = _extract_flow_error(nxt)
                if err:
                    raise HeadlessAuthError(err, 401)
                nxt = await self._request_flow_json(
                    client,
                    executor_url,
                    jar,
                    origin,
                    method="POST",
                    client_ip=client_ip,
                    body={"component": "ak-stage-password", "password": password},
                )

            err = _extract_flow_error(nxt)
            if err:
                raise HeadlessAuthError(err, 401)

            if nxt.get("component") == "ak-stage-authenticator-validate":
                self._cleanup()
                mfa_token = secrets.token_urlsafe(24)
                self._pending_mfa[mfa_token] = _PendingMfa(
                    jar=jar,
                    executor_url=executor_url,
                    origin=origin,
                    state=state,
                    code_verifier=verifier,
                    redirect_uri=redirect_uri,
                    expires_at=time.time() + MFA_TTL_SEC,
                )
                return {
                    "mfaRequired": True,
                    "mfaToken": mfa_token,
                    "deviceClasses": nxt.get("device_classes") or ["totp"],
                }

            if nxt.get("component") == "xak-flow-redirect" and nxt.get("to"):
                cb_url = await self._follow_to_oidc_callback(client, str(nxt["to"]), jar, origin, redirect_uri, client_ip)
                user, id_token = await self._exchange_oidc_callback(client, cb_url, state, verifier, redirect_uri)
                return {"mfaRequired": False, "user": user, "id_token": id_token}

            if nxt.get("component") == "ak-stage-access-denied":
                raise HeadlessAuthError("账号未激活或无权限访问 Beacon。", 403)

            raise HeadlessAuthError("登录未完成，请确认邮箱和密码后重试。", 401)

    async def verify_mfa(self, mfa_token: str, code: str, client_ip: str = "") -> tuple[dict[str, str], str]:
        self._cleanup()
        sess = self._pending_mfa.get(mfa_token)
        if not sess or sess.expires_at < time.time():
            self._pending_mfa.pop(mfa_token, None)
            raise HeadlessAuthError("二次验证已过期，请重新登录。", 401)
        trimmed = (code or "").strip()
        if not trimmed:
            raise HeadlessAuthError("请输入二次验证码。", 400)

        async with httpx.AsyncClient(timeout=HTTP_TIMEOUT) as client:
            nxt = await self._request_flow_json(
                client,
                sess.executor_url,
                sess.jar,
                sess.origin,
                method="POST",
                client_ip=client_ip,
                body={"component": "ak-stage-authenticator-validate", "code": trimmed},
            )
            err = _extract_flow_error(nxt)
            if err:
                raise HeadlessAuthError(err, 401)
            if nxt.get("component") == "xak-flow-redirect" and nxt.get("to"):
                self._pending_mfa.pop(mfa_token, None)
                cb_url = await self._follow_to_oidc_callback(
                    client, str(nxt["to"]), sess.jar, sess.origin, sess.redirect_uri, client_ip
                )
                return await self._exchange_oidc_callback(client, cb_url, sess.state, sess.code_verifier, sess.redirect_uri)
        raise HeadlessAuthError("二次验证失败，请检查验证码后重试。", 401)

    async def send_login_otp(self, raw_email: str, client_ip: str = "") -> dict[str, Any]:
        email = _require_email(raw_email)
        self._cleanup()
        now = time.time()
        until = self._otp_cooldown.get(email, 0.0)
        if until > now:
            wait = max(1, int(until - now) + 1)
            raise HeadlessAuthError(f"验证码发送太频繁，请在 {wait} 秒后重试。", 429)

        origin = self._origin()
        jar = SimpleCookieJar()
        executor_url = f"{origin}/api/v3/flows/executor/{settings.authentik_otp_flow}/"

        async with httpx.AsyncClient(timeout=HTTP_TIMEOUT) as client:
            init = await self._request_flow_json(client, executor_url, jar, origin, method="GET", client_ip=client_ip)
            if init.get("component") != "ak-stage-identification":
                raise HeadlessAuthError("验证码登录服务暂不可用，请稍后重试。", 503)

            nxt = await self._request_flow_json(
                client,
                executor_url,
                jar,
                origin,
                method="POST",
                client_ip=client_ip,
                body={"component": "ak-stage-identification", "uid_field": email},
            )
            if _extract_flow_error(nxt) or nxt.get("component") == "ak-stage-identification":
                raise HeadlessAuthError("该邮箱尚未注册，请先注册账号。", 404)

            challenges = nxt.get("device_challenges") or []
            cfg_stages = nxt.get("configuration_stages") or []
            if (
                nxt.get("component") == "ak-stage-authenticator-validate"
                and not any(c.get("device_class") == "email" for c in challenges)
                and cfg_stages
            ):
                nxt = await self._request_flow_json(
                    client,
                    executor_url,
                    jar,
                    origin,
                    method="POST",
                    client_ip=client_ip,
                    body={"component": "ak-stage-authenticator-validate", "selected_stage": cfg_stages[0]["pk"]},
                )
                err = _extract_flow_error(nxt)
                if err:
                    raise HeadlessAuthError(err, 400)

            stage_component: str
            if nxt.get("component") == "ak-stage-authenticator-email":
                if nxt.get("email_required"):
                    nxt = await self._request_flow_json(
                        client,
                        executor_url,
                        jar,
                        origin,
                        method="POST",
                        client_ip=client_ip,
                        body={"component": "ak-stage-authenticator-email", "email": email},
                    )
                    err = _extract_flow_error(nxt)
                    if err:
                        raise HeadlessAuthError(err, 400)
                stage_component = "ak-stage-authenticator-email"
            elif nxt.get("component") == "ak-stage-authenticator-validate":
                email_ch = next((c for c in (nxt.get("device_challenges") or []) if c.get("device_class") == "email"), None)
                if not email_ch:
                    raise HeadlessAuthError("该账号暂未启用邮箱验证码登录，请使用密码登录。", 400)
                nxt = await self._request_flow_json(
                    client,
                    executor_url,
                    jar,
                    origin,
                    method="POST",
                    client_ip=client_ip,
                    body={"component": "ak-stage-authenticator-validate", "selected_challenge": email_ch},
                )
                # 严格遵循避坑 2：放行预期 "Empty response"
                err = _extract_flow_error(nxt)
                if err and err.lower() != "empty response":
                    raise HeadlessAuthError(err, 400)
                stage_component = "ak-stage-authenticator-validate"
            else:
                raise HeadlessAuthError("当前账号无法发起邮箱验证码登录，请使用密码登录。", 400)

        otp_token = secrets.token_urlsafe(24)
        self._pending_otp[otp_token] = _PendingOtp(
            jar=jar,
            executor_url=executor_url,
            origin=origin,
            stage_component=stage_component,
            email=email,
            expires_at=now + OTP_TTL_SEC,
        )
        self._otp_cooldown[email] = now + COOLDOWN_SEC
        return {"ok": True, "otpToken": otp_token, "cooldownSeconds": COOLDOWN_SEC}

    async def verify_login_otp(self, otp_token: str, code: str, client_ip: str = "") -> tuple[dict[str, str], str]:
        self._cleanup()
        sess = self._pending_otp.get(otp_token)
        if not sess or sess.expires_at < time.time():
            self._pending_otp.pop(otp_token, None)
            raise HeadlessAuthError("验证码已过期，请重新获取。", 401)
        trimmed = (code or "").strip()
        if not OTP_CODE_RE.match(trimmed):
            raise HeadlessAuthError("请输入 6 位数字验证码。", 400)

        async with httpx.AsyncClient(timeout=HTTP_TIMEOUT) as client:
            nxt = await self._request_flow_json(
                client,
                sess.executor_url,
                sess.jar,
                sess.origin,
                method="POST",
                client_ip=client_ip,
                body={"component": sess.stage_component, "code": trimmed},
            )
            # 严格遵循避坑 9：输错验证码保留 otpToken 让用户直接重试
            err = _extract_flow_error(nxt)
            if err:
                raise HeadlessAuthError(err, 401)
            if nxt.get("component") == "xak-flow-redirect":
                self._pending_otp.pop(otp_token, None)
                return await self._silent_oidc_exchange(client, sess.jar, sess.origin, client_ip)
        raise HeadlessAuthError("验证码校验未通过，请重试。", 401)

    async def register(self, raw_email: str, password: str, name: str = "", client_ip: str = "") -> dict[str, Any]:
        email = _require_email(raw_email)
        if len(password or "") < 8:
            raise HeadlessAuthError("密码长度至少需要 8 位。", 400)
        self._cleanup()
        now = time.time()
        until = self._reg_cooldown.get(email, 0.0)
        if until > now:
            wait = max(1, int(until - now) + 1)
            raise HeadlessAuthError(f"验证码发送太频繁，请在 {wait} 秒后重试。", 429)

        display_name = (name or "").strip() or email.split("@", 1)[0] or "Beacon 用户"
        origin = self._origin()
        jar = SimpleCookieJar()
        executor_url = f"{origin}/api/v3/flows/executor/{settings.authentik_enroll_flow}/"

        async with httpx.AsyncClient(timeout=HTTP_TIMEOUT) as client:
            await self._cleanup_unverified_orphan(client, email)

            init = await self._request_flow_json(client, executor_url, jar, origin, method="GET", client_ip=client_ip)
            if init.get("component") != "ak-stage-prompt":
                raise HeadlessAuthError("注册服务暂不可用，请稍后重试。", 503)

            nxt = await self._request_flow_json(
                client,
                executor_url,
                jar,
                origin,
                method="POST",
                client_ip=client_ip,
                body={
                    "component": "ak-stage-prompt",
                    "username": email,
                    "email": email,
                    "name": display_name,
                    "password": password,
                    "password_repeat": password,
                },
            )
            err = _extract_flow_error(nxt)
            if err:
                raise HeadlessAuthError(err, 400)

            if nxt.get("component") == "ak-stage-authenticator-email":
                if nxt.get("email_required"):
                    nxt = await self._request_flow_json(
                        client,
                        executor_url,
                        jar,
                        origin,
                        method="POST",
                        client_ip=client_ip,
                        body={"component": "ak-stage-authenticator-email", "email": email},
                    )
                    err = _extract_flow_error(nxt)
                    if err:
                        raise HeadlessAuthError(err, 400)
                reg_token = secrets.token_urlsafe(24)
                self._pending_reg[reg_token] = _PendingOtp(
                    jar=jar,
                    executor_url=executor_url,
                    origin=origin,
                    stage_component="ak-stage-authenticator-email",
                    email=email,
                    password=password,
                    expires_at=now + OTP_TTL_SEC,
                )
                self._reg_cooldown[email] = now + COOLDOWN_SEC
                return {
                    "ok": True,
                    "verificationMethod": "otp",
                    "requiresEmailVerification": True,
                    "registerToken": reg_token,
                    "cooldownSeconds": COOLDOWN_SEC,
                    "message": "6 位注册验证码已发送到你的邮箱，10 分钟内有效。",
                }

            if nxt.get("component") == "ak-stage-email":
                self._reg_cooldown[email] = now + COOLDOWN_SEC
                return {
                    "ok": True,
                    "verificationMethod": "link",
                    "requiresEmailVerification": True,
                    "cooldownSeconds": COOLDOWN_SEC,
                    "message": "验证邮件已发送至你的邮箱，请打开邮件点击激活链接。",
                }

            if nxt.get("component") == "xak-flow-redirect":
                return {
                    "ok": True,
                    "verificationMethod": "none",
                    "requiresEmailVerification": False,
                    "message": "账号注册成功，请直接登录。",
                }

        raise HeadlessAuthError("注册未能完成，请检查填写信息后重试。", 400)

    async def verify_register_otp(self, register_token: str, code: str, client_ip: str = "") -> tuple[dict[str, str], str]:
        self._cleanup()
        sess = self._pending_reg.get(register_token)
        if not sess or sess.expires_at < time.time():
            self._pending_reg.pop(register_token, None)
            raise HeadlessAuthError("注册验证码已过期，请重新获取。", 401)
        trimmed = (code or "").strip()
        if not OTP_CODE_RE.match(trimmed):
            raise HeadlessAuthError("请输入 6 位数字验证码。", 400)

        async with httpx.AsyncClient(timeout=HTTP_TIMEOUT) as client:
            nxt = await self._request_flow_json(
                client,
                sess.executor_url,
                sess.jar,
                sess.origin,
                method="POST",
                client_ip=client_ip,
                body={"component": sess.stage_component, "code": trimmed},
            )
            err = _extract_flow_error(nxt)
            if err:
                raise HeadlessAuthError(err, 401)
            if nxt.get("component") == "xak-flow-redirect":
                self._pending_reg.pop(register_token, None)
                self._reg_cooldown.pop(sess.email, None)
                return await self._silent_oidc_exchange(client, sess.jar, sess.origin, client_ip)
        raise HeadlessAuthError("注册验证码校验未通过，请重试。", 401)

    async def forgot_password(self, raw_email: str, client_ip: str = "") -> dict[str, Any]:
        email = _require_email(raw_email)
        origin = self._origin()
        jar = SimpleCookieJar()
        executor_url = f"{origin}/api/v3/flows/executor/{settings.authentik_recovery_flow}/"

        async with httpx.AsyncClient(timeout=HTTP_TIMEOUT) as client:
            init = await self._request_flow_json(client, executor_url, jar, origin, method="GET", client_ip=client_ip)
            if init.get("component") != "ak-stage-identification":
                raise HeadlessAuthError("找回密码服务暂不可用，请稍后重试。", 503)
            await self._request_flow_json(
                client,
                executor_url,
                jar,
                origin,
                method="POST",
                client_ip=client_ip,
                body={"component": "ak-stage-identification", "uid_field": email},
            )
        return {"ok": True, "message": "如果该邮箱已注册，重置密码邮件已发送，请查收收件箱。"}

    async def delete_account(self, user_email: str, user_sub: str) -> dict[str, Any]:
        """严格遵循第七节共享 IdP 防误删护栏：单应用普通用户彻底删除，跨应用/管理员仅移出 beacon-users 组。"""
        token = settings.authentik_api_token.strip()
        if not token or not user_email:
            raise HeadlessAuthError("账号注销服务未配置。", 503)
        origin = self._origin()
        headers = {"Authorization": f"Bearer {token}", "Accept": "application/json"}

        async with httpx.AsyncClient(timeout=HTTP_TIMEOUT) as client:
            target = await self._find_authentik_user(client, user_email.strip().lower())
            if not target:
                raise HeadlessAuthError("未找到对应的认证账号。", 404)
            if target.get("uid") and user_sub and target["uid"] != user_sub:
                raise HeadlessAuthError("账号身份校验不一致，已中止操作。", 403)

            if self._is_beacon_only_user(target):
                res = await client.delete(f"{origin}/api/v3/core/users/{target['pk']}/", headers=headers)
                if res.status_code not in (200, 204):
                    raise HeadlessAuthError("注销账号失败，请稍后重试。", 502)
                return {"ok": True, "mode": "deleted_idp_user"}

            # 跨项目或管理员用户：仅移出 beacon-users 组，严禁删除全局账号
            grp = next((g for g in (target.get("groups_obj") or []) if g.get("name") == settings.authentik_app_group), None)
            if grp and grp.get("pk"):
                await client.post(
                    f"{origin}/api/v3/core/groups/{grp['pk']}/remove_user/",
                    headers={**headers, "Content-Type": "application/json"},
                    json={"pk": target["pk"]},
                )
            return {"ok": True, "mode": "removed_from_app_group"}


headless_auth = AuthentikHeadlessService()
