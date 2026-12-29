"""HTTP API for /settings — capability toggles, chat admins, roles, permissions."""

from __future__ import annotations

import logging

from aiohttp import web

from steward.data.chat_access import can_manage
from steward.features.catalog import SECTIONS, WEB_GAMES
from steward.features.settings import curse_options, service
from steward.api.auth import require_user
from steward.data.models.chat_settings import ChatSettings
from steward.data.models.role import Role, UserRole
from steward.data.repository import Repository

logger = logging.getLogger(__name__)


def _settings_for(repo: Repository, chat_id: int) -> ChatSettings:
    return repo.chat_settings_for(chat_id)


def _serialize_settings(settings: ChatSettings) -> dict:
    return {
        "chat_id": settings.chat_id,
        "enabled_capabilities": sorted(settings.enabled_capabilities),
        "disabled_features": sorted(settings.disabled_features),
        "chat_admins": sorted(settings.chat_admins),
        "onboarded": settings.onboarded,
        "curse_daily_chart_enabled": settings.curse_daily_chart_enabled,
    }


def _capabilities_meta() -> dict:
    from steward.features.registry import (
        CAPABILITIES_GROUPED,
        CAPABILITY_LABELS,
        feature_slug,
    )
    out: dict[str, dict] = {}
    for cap, groups in CAPABILITIES_GROUPED.items():
        feats = []
        for group in sorted(groups, key=lambda g: g[0].__name__):
            primary = group[0]
            bundled = [c.__name__.removesuffix("Feature") for c in group[1:]]
            feats.append({
                "slug": feature_slug(primary),
                "command": getattr(primary, "command", None),
                "description": getattr(primary, "description", "") or "",
                "passive": getattr(primary, "command", None) is None,
                "bundled_with": bundled,
            })
        out[cap] = {
            "label": CAPABILITY_LABELS.get(cap, cap),
            "features": feats,
        }
    return out


async def handle_user_chats_for_settings(request: web.Request):
    uid = require_user(request)
    repo = request.app["repository"]
    out = [{"id": uid, "name": "Личный чат с ботом", "is_chat_admin": True, "is_private": True}]
    for chat in repo.db.chats:
        if chat.id >= 0:
            continue
        admin = repo.is_chat_admin(uid, chat.id)
        if admin or repo.user_is_in_chat(uid, chat.id):
            out.append({"id": chat.id, "name": chat.name, "is_chat_admin": admin, "is_private": False})
    return web.json_response({"chats": out})


def _help_index(handlers, items, repo, chat_id, uid, admin):
    from datetime import date, timedelta
    from steward.features._special.help import HelpFeature

    catalog = HelpFeature(handlers).catalog(items, repo, uid, admin, include_disabled=True)
    commands = []
    for key, (item, handler) in catalog.items():
        if key not in service.FEATURES:
            commands.append({
                **item, "aliases": item["aliases"] or [],
                "guide": service.usage_pages(handler, repo, chat_id, uid, admin=admin),
            })
    cutoff = (date.today() - timedelta(days=30)).isoformat()
    recent = {key: stamp for key, stamp in repo.db.help_releases.items()
              if stamp >= cutoff and (key in catalog or key in WEB_GAMES)}
    return {
        "keys": list(catalog),
        "commands": commands,
        "games": {key: game.description for key, game in WEB_GAMES.items()},
        "recent": recent,
    }


async def handle_chat_settings_get(request: web.Request):
    uid = require_user(request)
    repo = request.app["repository"]
    chat_id = int(request.match_info["chat_id"])
    admin = await can_manage(repo, request.app.get("bot"), uid, chat_id)
    if not (admin or repo.user_is_in_chat(uid, chat_id)):
        raise web.HTTPForbidden()
    settings = _settings_for(repo, chat_id)
    items = list(service.cards(repo, chat_id, uid))
    from steward.features.registry import feature_class
    for item in items:
        item["guide"] = service.usage_pages(feature_class(item["key"])(), repo, chat_id, uid, admin=admin)
        for key, option in item["options"].items():
            if option["kind"] == "command" and item["active"]:
                option["detail"] = service.option_detail(repo, chat_id, key, uid)
                if admin:
                    option["actions"] = curse_options.controls(repo, uid, key)
    members = repo.users_in_chat(chat_id) if admin and chat_id < 0 else []
    return web.json_response({
        **_serialize_settings(settings),
        "capabilities": _capabilities_meta(),
        "sections": {key: title for key, title in SECTIONS.items() if any(i["section"] == key for i in items)},
        "features": items,
        "help": _help_index(request.app.get("handlers") or [], items, repo, chat_id, uid, admin),
        "members": [{"id": u.id, "name": f"@{u.username}" if u.username else u.first_name or str(u.id)}
                    for u in members],
        "is_chat_admin": admin,
        "is_global_admin": repo.is_admin(uid),
    })


async def handle_chat_settings_patch(request: web.Request):
    uid = require_user(request)
    repo: Repository = request.app["repository"]
    chat_id = int(request.match_info["chat_id"])
    if not await can_manage(repo, request.app.get("bot"), uid, chat_id):
        return web.json_response({"error": "forbidden"}, status=403)
    body = await request.json()
    if not isinstance(body, dict):
        return web.json_response({"error": "settings must be an object"}, status=400)
    settings = _settings_for(repo, chat_id)
    if "change" in body or "option" in body:
        try:
            if len(body) != 1:
                raise ValueError("Ожидается одно изменение")
            if "option" in body:
                option = body["option"]
                if not isinstance(option, dict) or set(option) != {"feature", "key", "value"}:
                    raise ValueError("Неверная настройка")
                value = option["value"]
                if option["feature"] == "curse" and isinstance(value, dict):
                    curse_options.apply(repo, uid, chat_id, option["key"], value.get("action"), value.get("text"))
                else:
                    service.change_option(repo, chat_id, option["feature"], option["key"], value)
            else:
                change = body["change"]
                if not isinstance(change, dict) or type(change.get("enabled")) is not bool:
                    raise ValueError("Неверное состояние")
                value = change["enabled"]
                if "feature" in change:
                    key = change["feature"]
                    entry = service.FEATURES.get(key)
                    if not entry or change.get("category", entry.category) != entry.category:
                        raise ValueError("Неизвестная функция")
                    service.change_feature(repo, chat_id, key, value, confirmed=change.get("confirmed"),
                                           global_admin=repo.is_admin(uid))
                elif set(change) == {"section", "enabled"}:
                    service.change_group(repo, chat_id, change["section"], value)
                elif set(change) == {"category", "enabled"}:
                    service.change_group(repo, chat_id, change["category"], value, section=False)
                else:
                    raise ValueError("Неверная группа")
        except PermissionError:
            raise web.HTTPForbidden()
        except (ValueError, TypeError) as exc:
            return web.json_response({"error": str(exc)}, status=400)
    else:
        # Older Mini Apps send complete sets, and chart preferences remain a scalar PATCH.
        from steward.features.registry import ALL_CAPABILITIES, CAPABILITIES, feature_slug
        for field in ("enabled_capabilities", "disabled_features"):
            if field in body and not (isinstance(body[field], list) and all(isinstance(v, str) for v in body[field])):
                return web.json_response({"error": f"{field} must be a list of strings"}, status=400)
        if "curse_daily_chart_enabled" in body and not isinstance(body["curse_daily_chart_enabled"], bool):
            return web.json_response({"error": "curse_daily_chart_enabled must be boolean"}, status=400)
        # Legacy set replacements must not grant access to restricted functions.
        protected = [e for e in service.FEATURES.values() if e.confirm or e.section == "system"]
        previous = {e.key: service.enabled(repo, chat_id, e.key) for e in protected}
        if "enabled_capabilities" in body:
            settings.enabled_capabilities = set(body["enabled_capabilities"]) & ALL_CAPABILITIES
        if "disabled_features" in body:
            valid = {feature_slug(cls) for classes in CAPABILITIES.values() for cls in classes}
            settings.disabled_features = set(body["disabled_features"]) & valid
        if "enabled_capabilities" in body or "disabled_features" in body:
            for entry in protected:
                service.set_enabled(settings, entry.category, previous[entry.key], entry.key)
        if "curse_daily_chart_enabled" in body:
            settings.curse_daily_chart_enabled = body["curse_daily_chart_enabled"]
    await repo.save()
    return web.json_response(_serialize_settings(settings))


async def handle_chat_admin_add(request: web.Request):
    uid = require_user(request)
    repo: Repository = request.app["repository"]
    chat_id = int(request.match_info["chat_id"])
    if chat_id >= 0 or not await can_manage(repo, request.app.get("bot"), uid, chat_id):
        return web.json_response({"error": "forbidden"}, status=403)
    body = await request.json()
    target = int(body.get("user_id", 0))
    if target == 0:
        return web.json_response({"error": "user_id required"}, status=400)
    if not repo.user_is_in_chat(target, chat_id):
        return web.json_response({"error": "user is not a chat member"}, status=400)
    settings = _settings_for(repo, chat_id)
    settings.chat_admins.add(target)
    await repo.save()
    return web.json_response(_serialize_settings(settings))


async def handle_chat_admin_remove(request: web.Request):
    uid = require_user(request)
    repo: Repository = request.app["repository"]
    chat_id = int(request.match_info["chat_id"])
    target = int(request.match_info["user_id"])
    if chat_id >= 0 or not await can_manage(repo, request.app.get("bot"), uid, chat_id):
        return web.json_response({"error": "forbidden"}, status=403)
    settings = _settings_for(repo, chat_id)
    settings.chat_admins.discard(target)
    await repo.save()
    return web.json_response(_serialize_settings(settings))


# ── Roles ───────────────────────────────────────────────────────────────────

def _serialize_role(repo: Repository, role: Role) -> dict:
    return {
        "id": role.id,
        "name": role.name,
        "permissions": sorted(role.permissions),
        "user_ids": sorted(
            ur.user_id for ur in repo.db.user_roles if ur.role_id == role.id
        ),
    }


def _require_global(request: web.Request) -> tuple[int, Repository] | web.Response:
    uid = require_user(request)
    repo: Repository = request.app["repository"]
    if not repo.is_admin(uid):
        return web.json_response({"error": "forbidden"}, status=403)
    return uid, repo


async def handle_roles_list(request: web.Request):
    result = _require_global(request)
    if isinstance(result, web.Response):
        return result
    uid, repo = result
    return web.json_response([_serialize_role(repo, r) for r in repo.db.roles])


async def handle_roles_create(request: web.Request):
    result = _require_global(request)
    if isinstance(result, web.Response):
        return result
    uid, repo = result
    body = await request.json()
    name = str(body.get("name", "")).strip()
    if not name:
        return web.json_response({"error": "name required"}, status=400)
    perms = body.get("permissions", []) or []
    next_id = max((r.id for r in repo.db.roles), default=0) + 1
    role = Role(id=next_id, name=name, permissions={str(p) for p in perms})
    repo.db.roles.append(role)
    await repo.save()
    return web.json_response(_serialize_role(repo, role), status=201)


async def handle_roles_patch(request: web.Request):
    result = _require_global(request)
    if isinstance(result, web.Response):
        return result
    uid, repo = result
    role_id = int(request.match_info["role_id"])
    role = next((r for r in repo.db.roles if r.id == role_id), None)
    if role is None:
        return web.json_response({"error": "not found"}, status=404)
    body = await request.json()
    if "name" in body:
        name = str(body["name"]).strip()
        if name:
            role.name = name
    if "permissions" in body:
        perms = body["permissions"] or []
        role.permissions = {str(p) for p in perms}
    await repo.save()
    return web.json_response(_serialize_role(repo, role))


async def handle_roles_delete(request: web.Request):
    result = _require_global(request)
    if isinstance(result, web.Response):
        return result
    uid, repo = result
    role_id = int(request.match_info["role_id"])
    repo.db.roles = [r for r in repo.db.roles if r.id != role_id]
    repo.db.user_roles = [ur for ur in repo.db.user_roles if ur.role_id != role_id]
    await repo.save()
    return web.json_response({"ok": True})


async def handle_role_user_add(request: web.Request):
    result = _require_global(request)
    if isinstance(result, web.Response):
        return result
    uid, repo = result
    role_id = int(request.match_info["role_id"])
    body = await request.json()
    target = int(body.get("user_id", 0))
    if target == 0:
        return web.json_response({"error": "user_id required"}, status=400)
    user = _user_for(repo, target)
    if user is None or user.is_bot:
        return web.json_response({"error": "user not found"}, status=400)
    role = next((r for r in repo.db.roles if r.id == role_id), None)
    if role is None:
        return web.json_response({"error": "not found"}, status=404)
    if not any(ur.user_id == target and ur.role_id == role_id for ur in repo.db.user_roles):
        repo.db.user_roles.append(UserRole(user_id=target, role_id=role_id))
        await repo.save()
    return web.json_response(_serialize_role(repo, role))


async def handle_role_user_remove(request: web.Request):
    result = _require_global(request)
    if isinstance(result, web.Response):
        return result
    uid, repo = result
    role_id = int(request.match_info["role_id"])
    target = int(request.match_info["user_id"])
    repo.db.user_roles = [
        ur for ur in repo.db.user_roles
        if not (ur.role_id == role_id and ur.user_id == target)
    ]
    await repo.save()
    role = next((r for r in repo.db.roles if r.id == role_id), None)
    if role is None:
        return web.json_response({"ok": True})
    return web.json_response(_serialize_role(repo, role))


# ── Permissions catalogue ───────────────────────────────────────────────────

async def handle_permissions(request: web.Request):
    """List all permissions known to the bot (subcommand-attached + currently
    assigned to roles). Global-admin only."""
    result = _require_global(request)
    if isinstance(result, web.Response):
        return result
    uid, repo = result
    handlers = request.app.get("handlers") or []
    seen: dict[str, list[dict]] = {}
    for h in handlers:
        feature_name = h.__class__.__name__
        cmd = getattr(h, "command", None)
        for sub in getattr(h, "_subcommands", []) or []:
            if not sub.permission:
                continue
            usage = sub.raw or ""
            seen.setdefault(sub.permission, []).append({
                "feature": feature_name,
                "command": cmd,
                "subcommand": usage,
                "description": sub.description,
            })
    # include perms attached to roles but unknown
    for r in repo.db.roles:
        for p in r.permissions:
            seen.setdefault(p, [])
    out = [
        {"slug": slug, "used_by": used_by}
        for slug, used_by in sorted(seen.items())
    ]
    return web.json_response(out)


# ── User preferences ────────────────────────────────────────────────────────

def _user_for(repo: Repository, uid: int):
    return next((u for u in repo.db.users if u.id == uid), None)


_PREF_FIELDS = ("fr_notifications_enabled", "bills_notifications_enabled")


def _serialize_prefs(repo, uid) -> dict:
    user = _user_for(repo, uid)
    prefs = next((p for p in repo.db.bill_notification_prefs if p.telegram_id == uid), None)
    return {**{f: getattr(user, f, True) for f in _PREF_FIELDS}, "quiet": [prefs.quiet_start, prefs.quiet_end] if prefs else [0, 24]}


async def handle_user_preferences_get(request: web.Request):
    uid = require_user(request)
    repo: Repository = request.app["repository"]
    return web.json_response(_serialize_prefs(repo, uid))


async def handle_user_preferences_patch(request: web.Request):
    uid = require_user(request)
    repo: Repository = request.app["repository"]
    user = _user_for(repo, uid)
    if user is None:
        return web.json_response(
            {"error": "user not found — write something first"},
            status=404,
        )
    body = await request.json()
    if not isinstance(body, dict) or any(type(body[f]) is not bool for f in _PREF_FIELDS if f in body):
        raise web.HTTPBadRequest()
    if "quiet" in body:
        hours = body["quiet"]
        if not (isinstance(hours, list) and len(hours) == 2 and all(type(h) is int for h in hours)
                and 0 <= hours[0] <= 23 and 0 <= hours[1] <= 24):
            raise web.HTTPBadRequest()
        prefs = repo.get_bill_notification_prefs(uid)
        prefs.quiet_start, prefs.quiet_end = hours
    for field in _PREF_FIELDS:
        if field in body:
            setattr(user, field, body[field])
    await repo.save()
    return web.json_response(_serialize_prefs(repo, uid))


# ── Registration ────────────────────────────────────────────────────────────

def register_routes(app: web.Application) -> None:
    app.router.add_get("/api/settings/chats", handle_user_chats_for_settings)
    app.router.add_get("/api/chats/{chat_id}/settings", handle_chat_settings_get)
    app.router.add_patch("/api/chats/{chat_id}/settings", handle_chat_settings_patch)
    app.router.add_post("/api/chats/{chat_id}/admins", handle_chat_admin_add)
    app.router.add_delete("/api/chats/{chat_id}/admins/{user_id}", handle_chat_admin_remove)
    app.router.add_get("/api/roles", handle_roles_list)
    app.router.add_post("/api/roles", handle_roles_create)
    app.router.add_patch("/api/roles/{role_id}", handle_roles_patch)
    app.router.add_delete("/api/roles/{role_id}", handle_roles_delete)
    app.router.add_post("/api/roles/{role_id}/users", handle_role_user_add)
    app.router.add_delete("/api/roles/{role_id}/users/{user_id}", handle_role_user_remove)
    app.router.add_get("/api/permissions", handle_permissions)
    app.router.add_get("/api/user/me/preferences", handle_user_preferences_get)
    app.router.add_patch("/api/user/me/preferences", handle_user_preferences_patch)
