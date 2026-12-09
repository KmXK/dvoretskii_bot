"""Mini App login, sessions and user avatars."""
from __future__ import annotations

import asyncio
import logging

from aiohttp import web

from steward.api.auth import (
    clear_session_cookie,
    login_client_id,
    require_user,
    session_user_id,
    set_session_cookie,
    validate_login_widget,
    validate_oidc_id_token,
    validate_webapp_init_data,
)
from steward.data.models.user import User
from steward.data.repository import Repository
from steward.helpers.avatars import (
    cached_avatar_path,
    has_cached_avatar,
    save_photo_from_url,
    try_fetch_from_bot,
)

logger = logging.getLogger(__name__)

async def handle_auth_config(request: web.Request):
    bot = request.app.get("bot")
    bot_username = getattr(bot, "username", None) if bot else None
    return web.json_response({
        "bot_username": bot_username,
        "client_id": login_client_id(),
    })


async def _ingest_auth_user(
    repository: Repository,
    user_id: int,
    username: str | None,
    first_name: str | None,
) -> None:
    if not (username or first_name):
        return
    u = next((x for x in repository.db.users if x.id == user_id), None)
    changed = False
    if u is None:
        repository.db.users.append(User(user_id, username, [], first_name=first_name))
        changed = True
    else:
        if username and u.username != username:
            u.username = username
            changed = True
        if first_name and u.first_name != first_name:
            u.first_name = first_name
            changed = True
    if changed:
        await repository.save()


_AVATAR_BG_TASKS: set[asyncio.Task] = set()


def _schedule_bot_avatar_fallback(request: web.Request, user_id: int) -> None:
    if has_cached_avatar(user_id):
        return
    bot = request.app.get("bot")
    if bot is None:
        return

    async def _do():
        try:
            await try_fetch_from_bot(bot, user_id)
        except Exception:
            logger.exception("bot-api avatar fallback for %s failed", user_id)

    task = asyncio.create_task(_do())
    _AVATAR_BG_TASKS.add(task)
    task.add_done_callback(_AVATAR_BG_TASKS.discard)


async def _capture_avatar_on_auth(
    request: web.Request, user_id: int, photo_url: str | None
) -> None:
    if photo_url:
        try:
            path = await save_photo_from_url(user_id, photo_url)
            if path is not None:
                return
        except Exception:
            logger.exception("photo_url capture for %s failed", user_id)
    _schedule_bot_avatar_fallback(request, user_id)


def _schedule_avatar_capture(
    request: web.Request, user_id: int, photo_url: str | None
) -> None:
    if has_cached_avatar(user_id):
        return

    async def _do():
        try:
            await _capture_avatar_on_auth(request, user_id, photo_url)
        except Exception:
            logger.exception("avatar capture for %s failed", user_id)

    task = asyncio.create_task(_do())
    _AVATAR_BG_TASKS.add(task)
    task.add_done_callback(_AVATAR_BG_TASKS.discard)


async def handle_auth_webapp(request: web.Request):
    repository: Repository = request.app["repository"]
    body = await request.json()
    user = validate_webapp_init_data(str(body.get("initData", "")))
    if not user:
        logger.info("auth/webapp: invalid initData (origin=%s)", request.headers.get("Origin"))
        return web.json_response({"error": "invalid initData"}, status=403)
    uid = int(user["id"])
    try:
        await _ingest_auth_user(repository, uid, user.get("username"), user.get("first_name"))
    except Exception:
        logger.exception("auth/webapp: ingest_user failed for %s — continuing", uid)
    _schedule_avatar_capture(request, uid, user.get("photo_url"))
    resp = web.json_response({"user_id": uid})
    set_session_cookie(resp, uid)
    return resp


async def handle_auth_widget(request: web.Request):
    repository: Repository = request.app["repository"]
    body = await request.json()
    user = validate_login_widget(body)
    if not user:
        logger.info(
            "auth/widget: invalid signature (origin=%s, keys=%s)",
            request.headers.get("Origin"),
            sorted(body.keys()) if isinstance(body, dict) else type(body).__name__,
        )
        return web.json_response({"error": "invalid signature"}, status=403)
    uid = int(user["id"])
    try:
        await _ingest_auth_user(repository, uid, user.get("username"), user.get("first_name"))
    except Exception:
        logger.exception("auth/widget: ingest_user failed for %s — continuing", uid)
    _schedule_avatar_capture(request, uid, user.get("photo_url"))
    resp = web.json_response({"user_id": uid})
    set_session_cookie(resp, uid)
    return resp


async def handle_auth_oidc(request: web.Request):
    repository: Repository = request.app["repository"]
    body = await request.json()
    user = await asyncio.to_thread(
        validate_oidc_id_token,
        str(body.get("id_token", "")),
    )
    if not user:
        logger.info("auth/oidc: invalid id_token (origin=%s)", request.headers.get("Origin"))
        return web.json_response({"error": "invalid id_token"}, status=403)
    uid = int(user["id"])
    try:
        await _ingest_auth_user(repository, uid, user.get("username"), user.get("first_name"))
    except Exception:
        logger.exception("auth/oidc: ingest_user failed for %s — continuing", uid)
    photo_url = user.get("photo_url")
    logger.info("auth/oidc: photo_url for %s = %s", uid, photo_url or "<empty>")
    _schedule_avatar_capture(request, uid, photo_url)
    resp = web.json_response({"user_id": uid})
    set_session_cookie(resp, uid)
    return resp


async def handle_auth_me(request: web.Request):
    repository: Repository = request.app["repository"]
    uid = session_user_id(request)
    if uid is None:
        return web.json_response({"authenticated": False})
    user = next((u for u in repository.db.users if u.id == uid), None)
    return web.json_response({
        "authenticated": True,
        "user_id": uid,
        "username": user.username if user else None,
        "first_name": user.first_name if user else None,
        "is_admin": uid in repository.db.admin_ids,
        "permissions": sorted(repository.permissions_of(uid)),
    })


async def handle_auth_logout(request: web.Request):
    resp = web.json_response({"ok": True})
    clear_session_cookie(resp)
    return resp


_AVATAR_CONTENT_TYPE = {
    "jpg": "image/jpeg",
    "jpeg": "image/jpeg",
    "png": "image/png",
    "webp": "image/webp",
}


async def handle_get_avatar(request: web.Request):
    require_user(request)
    try:
        target_uid = int(request.match_info["user_id"])
    except (KeyError, ValueError):
        raise web.HTTPNotFound()
    path = cached_avatar_path(target_uid)
    if path is None:
        raise web.HTTPNotFound()
    ct = _AVATAR_CONTENT_TYPE.get(path.suffix.lstrip(".").lower(), "application/octet-stream")
    return web.FileResponse(
        path,
        headers={
            "Cache-Control": "private, max-age=300",
            "Content-Type": ct,
        },
    )


def register_routes(app: web.Application) -> None:
    app.router.add_get("/api/auth/config", handle_auth_config)
    app.router.add_post("/api/auth/webapp", handle_auth_webapp)
    app.router.add_post("/api/auth/widget", handle_auth_widget)
    app.router.add_post("/api/auth/oidc", handle_auth_oidc)
    app.router.add_get("/api/auth/me", handle_auth_me)
    app.router.add_post("/api/auth/logout", handle_auth_logout)
    app.router.add_get("/api/avatars/{user_id}", handle_get_avatar)
