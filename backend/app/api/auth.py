from __future__ import annotations

import logging
from typing import Any
from urllib.parse import urlencode

from authlib.integrations.starlette_client import OAuth
from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import RedirectResponse

from ..config import settings

logger = logging.getLogger("beacon.auth")
auth_router = APIRouter()

_oauth = OAuth()
_registered_issuer = ""


def _get_oidc_client():
    global _registered_issuer
    issuer = settings.oidc_issuer.strip().rstrip("/") + "/"
    if not settings.oidc_enabled:
        raise HTTPException(status_code=503, detail="OIDC is not configured")

    if _registered_issuer != issuer or "authentik" not in _oauth._clients:
        kwargs: dict[str, Any] = {
            "server_metadata_url": f"{issuer}.well-known/openid-configuration",
            "client_id": settings.oidc_client_id.strip(),
            "client_kwargs": {
                "scope": "openid email profile",
                "code_challenge_method": "S256",
            },
        }
        if settings.oidc_client_secret.strip():
            kwargs["client_secret"] = settings.oidc_client_secret.strip()
        _oauth.register("authentik", **kwargs)
        _registered_issuer = issuer

    return _oauth.authentik


def _resolve_redirect_uri(request: Request) -> str:
    if settings.oidc_redirect_uri.strip():
        return settings.oidc_redirect_uri.strip()
    if settings.public_base_url.strip():
        return f"{settings.public_base_url.strip().rstrip('/')}/auth/callback"
    return str(request.url_for("auth_callback"))


def _safe_next_path(raw: str | None) -> str:
    if not raw or not raw.startswith("/") or raw.startswith("//"):
        return "/"
    return raw


def _is_valid_api_token(request: Request) -> bool:
    token = settings.beacon_api_token.strip()
    if not token:
        return False
    auth = request.headers.get("Authorization", "")
    header_token = request.headers.get("X-Beacon-Token", "")
    return auth == f"Bearer {token}" or header_token == token


def require_auth(request: Request) -> dict[str, Any]:
    """统一鉴权依赖：机器/Agent Token 优先，其次 Authentik OIDC Session。"""
    if _is_valid_api_token(request):
        return {"sub": "api-token", "username": "automation", "via": "api_token"}

    if settings.oidc_enabled:
        user = request.session.get("user")
        if not user:
            raise HTTPException(
                status_code=401,
                detail="Authentication required",
                headers={"X-Beacon-Login-Url": "/auth/login"},
            )
        return user

    if settings.beacon_api_token.strip():
        raise HTTPException(status_code=401, detail="Unauthorized")

    return {"sub": "local-dev", "username": "local", "via": "local_open"}


@auth_router.get("/api/v1/auth/me")
def auth_me(request: Request) -> dict[str, Any]:
    user = request.session.get("user")
    return {
        "oidc_enabled": settings.oidc_enabled,
        "authenticated": bool(user) if settings.oidc_enabled else True,
        "user": user,
        "login_url": "/auth/login",
        "logout_url": "/auth/logout",
    }


@auth_router.get("/auth/login")
async def auth_login(request: Request, next: str = "/"):
    if not settings.oidc_enabled:
        return RedirectResponse(url=_safe_next_path(next), status_code=302)
    request.session["post_login_next"] = _safe_next_path(next)
    client = _get_oidc_client()
    redirect_uri = _resolve_redirect_uri(request)
    return await client.authorize_redirect(request, redirect_uri)


@auth_router.get("/auth/callback", name="auth_callback")
async def auth_callback(request: Request):
    if not settings.oidc_enabled:
        return RedirectResponse(url="/", status_code=302)

    client = _get_oidc_client()
    try:
        token = await client.authorize_access_token(request)
    except Exception as exc:
        logger.warning("OIDC callback failed: %s", exc)
        return RedirectResponse(url="/?auth_error=oidc_callback_failed", status_code=302)

    userinfo = token.get("userinfo")
    if not userinfo:
        try:
            userinfo = await client.userinfo(token=token)
        except Exception as exc:
            logger.warning("OIDC userinfo fetch failed: %s", exc)
            return RedirectResponse(url="/?auth_error=userinfo_failed", status_code=302)

    username = str(userinfo.get("preferred_username") or userinfo.get("name") or userinfo.get("email") or userinfo.get("sub") or "")
    email = str(userinfo.get("email") or "")
    name = str(userinfo.get("name") or username)
    sub = str(userinfo.get("sub") or username)

    allowed = settings.allowed_user_set
    if allowed and username.lower() not in allowed and email.lower() not in allowed:
        request.session.clear()
        return RedirectResponse(url="/?auth_error=forbidden_user", status_code=302)

    request.session["user"] = {
        "sub": sub,
        "username": username,
        "email": email,
        "name": name,
    }
    if token.get("id_token"):
        request.session["id_token"] = str(token["id_token"])

    next_path = _safe_next_path(request.session.pop("post_login_next", "/"))
    return RedirectResponse(url=next_path, status_code=302)


@auth_router.post("/api/v1/auth/logout")
async def api_logout(request: Request) -> dict[str, Any]:
    id_token = request.session.get("id_token", "")
    request.session.clear()
    end_session_url = ""
    if settings.oidc_enabled:
        try:
            client = _get_oidc_client()
            metadata = await client.load_server_metadata()
            endpoint = metadata.get("end_session_endpoint", "")
            if endpoint:
                params: dict[str, str] = {}
                if id_token:
                    params["id_token_hint"] = id_token
                if settings.public_base_url.strip():
                    params["post_logout_redirect_uri"] = settings.public_base_url.strip().rstrip("/") + "/"
                end_session_url = f"{endpoint}?{urlencode(params)}" if params else endpoint
        except Exception:
            end_session_url = ""
    return {"ok": True, "end_session_url": end_session_url}


@auth_router.get("/auth/logout")
async def auth_logout_redirect(request: Request):
    res = await api_logout(request)
    target = res.get("end_session_url") or "/"
    return RedirectResponse(url=target, status_code=302)
