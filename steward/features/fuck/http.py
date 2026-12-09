"""Manage /fuck assets and their media."""
from __future__ import annotations

import asyncio
import json
import logging
import time
import uuid
from pathlib import Path
from urllib.parse import urlparse

import aiohttp
from aiohttp import web

from steward.api.auth import require_user
from steward.data.models.fuck_asset import FuckAsset
from steward.data.repository import Repository

logger = logging.getLogger(__name__)

ASSETS_DIR = Path("data/fuck")
ALLOWED_SCOPES = {"global", "personal"}
ALLOWED_EXTENSIONS = {"webp", "gif", "mp4", "webm", "mov"}
MAX_FILE_BYTES = 30 * 1024 * 1024  # 30 MB


# === Helpers ===

def _serialize_asset(repository: Repository, asset, viewer_id: int) -> dict:
    owner_username = None
    for u in repository.db.users:
        if u.id == asset.owner_id:
            owner_username = u.username
            break
    return {
        "id": asset.id,
        "owner_id": asset.owner_id,
        "owner_username": owner_username,
        "name": asset.name,
        "scope": asset.scope,
        "extension": asset.extension,
        "created_at": asset.created_at,
        "can_edit": viewer_id == asset.owner_id or viewer_id in repository.db.admin_ids,
        "media_url": f"/api/fuck/assets/{asset.id}/media",
    }


def _find_asset(repository: Repository, asset_id: str):
    return next((a for a in repository.db.fuck_assets if a.id == asset_id), None)


def _assert_writable(repository: Repository, asset, user_id: int) -> None:
    if user_id == asset.owner_id:
        return
    if user_id in repository.db.admin_ids:
        return
    raise web.HTTPForbidden(reason="not owner or admin")


def _asset_dir(asset) -> Path:
    return ASSETS_DIR / str(asset.owner_id)


def _asset_paths(asset) -> tuple[Path, Path]:
    d = _asset_dir(asset)
    return d / f"{asset.id}.{asset.extension}", d / f"{asset.id}.json"


async def handle_list_assets(request: web.Request):
    repository: Repository = request.app["repository"]
    viewer = require_user(request)
    is_admin = viewer in repository.db.admin_ids
    out = []
    for asset in repository.db.fuck_assets:
        if not is_admin:
            # Non-admin sees: own assets + global assets + personal assets where they share a chat with the owner
            if asset.owner_id == viewer:
                pass
            elif asset.scope == "global":
                pass
            elif asset.scope == "personal":
                owner = next((u for u in repository.db.users if u.id == asset.owner_id), None)
                viewer_user = next((u for u in repository.db.users if u.id == viewer), None)
                if owner is None or viewer_user is None:
                    continue
                shared_chats = set(owner.chat_ids or []) & set(viewer_user.chat_ids or [])
                if not shared_chats:
                    continue
            else:
                continue
        out.append(_serialize_asset(repository, asset, viewer))
    out.sort(key=lambda a: a["created_at"], reverse=True)
    return web.json_response(out)


_CT_TO_EXT = {
    "image/gif": "gif",
    "image/webp": "webp",
    "video/mp4": "mp4",
    "video/webm": "webm",
    "video/quicktime": "mov",
}


def _detect_ext_from_url_or_ct(url: str, content_type: str) -> str | None:
    path = urlparse(url).path
    if "." in path:
        cand = path.rsplit(".", 1)[-1].lower()
        if cand in ALLOWED_EXTENSIONS:
            return cand
    return _CT_TO_EXT.get(content_type)


async def handle_fetch_url(request: web.Request):
    require_user(request)
    try:
        body = await request.json()
    except Exception:
        return web.json_response({"error": "invalid JSON"}, status=400)
    url = str(body.get("url") or "").strip()
    if not url:
        return web.json_response({"error": "missing url"}, status=400)
    parsed = urlparse(url)
    if parsed.scheme not in ("http", "https") or not parsed.netloc:
        return web.json_response({"error": "url must be http(s)"}, status=400)

    timeout = aiohttp.ClientTimeout(total=30)
    try:
        async with aiohttp.ClientSession(timeout=timeout) as session:
            async with session.get(url, allow_redirects=True) as resp:
                if resp.status != 200:
                    return web.json_response({"error": f"HTTP {resp.status}"}, status=400)
                if resp.content_length is not None and resp.content_length > MAX_FILE_BYTES:
                    return web.json_response({"error": "file too large"}, status=413)
                buf = bytearray()
                async for chunk in resp.content.iter_chunked(64 * 1024):
                    buf.extend(chunk)
                    if len(buf) > MAX_FILE_BYTES:
                        return web.json_response({"error": "file too large"}, status=413)
                content_type = (resp.headers.get("Content-Type") or "").split(";")[0].strip().lower()
                final_url = str(resp.url)
    except aiohttp.ClientError as e:
        return web.json_response({"error": f"fetch failed: {e}"}, status=400)
    except asyncio.TimeoutError:
        return web.json_response({"error": "fetch timeout"}, status=504)

    ext = _detect_ext_from_url_or_ct(final_url, content_type)
    if ext not in ALLOWED_EXTENSIONS:
        return web.json_response(
            {"error": f"unsupported media type: {content_type or 'unknown'}"},
            status=400,
        )

    stem = (urlparse(final_url).path.rsplit("/", 1)[-1] or "download").rsplit(".", 1)[0]
    filename = f"{stem or 'download'}.{ext}"
    logger.info("/fuck fetch-url: %s bytes from %s (ext=%s)", len(buf), final_url, ext)
    return web.Response(
        body=bytes(buf),
        headers={
            "Content-Type": _EXT_CONTENT_TYPE.get(ext, "application/octet-stream"),
            "X-Filename": filename,
            "Access-Control-Expose-Headers": "X-Filename",
            "Cache-Control": "no-store",
        },
    )


async def handle_create_asset(request: web.Request):
    repository: Repository = request.app["repository"]
    uid = require_user(request)

    file_bytes: bytes | None = None
    file_ext: str | None = None
    annotation: dict | None = None
    name: str = ""
    scope: str = "global"

    reader = await request.multipart()
    async for field in reader:
        if field.name == "file":
            filename = field.filename or ""
            ext = filename.rsplit(".", 1)[-1].lower() if "." in filename else ""
            if ext not in ALLOWED_EXTENSIONS:
                return web.json_response({"error": f"unsupported extension: {ext or '?'}"}, status=400)
            file_ext = ext
            buf = bytearray()
            while True:
                chunk = await field.read_chunk(64 * 1024)
                if not chunk:
                    break
                buf.extend(chunk)
                if len(buf) > MAX_FILE_BYTES:
                    return web.json_response({"error": "file too large"}, status=413)
            file_bytes = bytes(buf)
        elif field.name == "annotations":
            try:
                annotation = json.loads((await field.read()).decode("utf-8"))
            except Exception:
                return web.json_response({"error": "annotations is not valid JSON"}, status=400)
        elif field.name == "name":
            name = (await field.read()).decode("utf-8").strip()
        elif field.name == "scope":
            scope = (await field.read()).decode("utf-8").strip()

    if not file_bytes or not file_ext:
        return web.json_response({"error": "missing file"}, status=400)
    if not annotation:
        return web.json_response({"error": "missing annotations"}, status=400)
    if not name:
        return web.json_response({"error": "missing name"}, status=400)
    if scope not in ALLOWED_SCOPES:
        return web.json_response({"error": "invalid scope"}, status=400)

    asset_id = uuid.uuid4().hex
    owner_dir = ASSETS_DIR / str(uid)
    owner_dir.mkdir(parents=True, exist_ok=True)

    media_path = owner_dir / f"{asset_id}.{file_ext}"
    ann_path = owner_dir / f"{asset_id}.json"
    media_path.write_bytes(file_bytes)
    ann_path.write_text(json.dumps(annotation, ensure_ascii=False, indent=2), encoding="utf-8")

    asset = FuckAsset(
        id=asset_id,
        owner_id=uid,
        name=name[:100],
        scope=scope,
        extension=file_ext,
        created_at=int(time.time()),
    )
    repository.db.fuck_assets.append(asset)
    await repository.save()
    logger.info("/fuck create: %s by user %s (scope=%s, ext=%s)", asset_id, uid, scope, file_ext)
    return web.json_response(_serialize_asset(repository, asset, uid))


async def handle_delete_asset(request: web.Request):
    repository: Repository = request.app["repository"]
    uid = require_user(request)
    asset_id = request.match_info["id"]
    asset = _find_asset(repository, asset_id)
    if asset is None:
        return web.json_response({"error": "not found"}, status=404)
    _assert_writable(repository, asset, uid)

    media, ann = _asset_paths(asset)
    for p in (media, ann):
        try:
            p.unlink(missing_ok=True)
        except Exception:
            logger.warning("failed to delete %s", p, exc_info=True)
    repository.db.fuck_assets[:] = [a for a in repository.db.fuck_assets if a.id != asset_id]
    await repository.save()
    return web.json_response({"ok": True})


async def handle_patch_asset(request: web.Request):
    repository: Repository = request.app["repository"]
    uid = require_user(request)
    asset_id = request.match_info["id"]
    asset = _find_asset(repository, asset_id)
    if asset is None:
        return web.json_response({"error": "not found"}, status=404)
    _assert_writable(repository, asset, uid)

    body = await request.json()
    if "name" in body:
        name = str(body["name"]).strip()
        if name:
            asset.name = name[:100]
    if "scope" in body:
        scope = str(body["scope"])
        if scope in ALLOWED_SCOPES:
            asset.scope = scope
    if "annotations" in body:
        annotations = body["annotations"]
        if not isinstance(annotations, dict):
            return web.json_response({"error": "annotations must be an object"}, status=400)
        kfs = annotations.get("keyframes") or {}
        ka = kfs.get("a") if isinstance(kfs, dict) else None
        kb = kfs.get("b") if isinstance(kfs, dict) else None
        _, ann_path = _asset_paths(asset)
        ann_path.parent.mkdir(parents=True, exist_ok=True)
        ann_path.write_text(json.dumps(annotations, ensure_ascii=False, indent=2), encoding="utf-8")
        logger.info(
            "/fuck patch: %s by user %s keyframes A=%d B=%d -> %s (%d bytes)",
            asset_id, uid,
            len(ka) if isinstance(ka, list) else -1,
            len(kb) if isinstance(kb, list) else -1,
            ann_path, ann_path.stat().st_size,
        )
    await repository.save()
    return web.json_response(_serialize_asset(repository, asset, uid))


_EXT_CONTENT_TYPE = {
    "gif": "image/gif",
    "webp": "image/webp",
    "mp4": "video/mp4",
    "webm": "video/webm",
    "mov": "video/quicktime",
}


async def handle_get_asset_media(request: web.Request):
    repository: Repository = request.app["repository"]
    require_user(request)
    asset = _find_asset(repository, request.match_info["id"])
    if asset is None:
        raise web.HTTPNotFound()
    media, _ = _asset_paths(asset)
    if not media.exists():
        raise web.HTTPNotFound()
    headers = {"Cache-Control": "private, max-age=300"}
    ct = _EXT_CONTENT_TYPE.get(asset.extension)
    if ct:
        headers["Content-Type"] = ct
    return web.FileResponse(media, headers=headers)


async def handle_get_asset_data(request: web.Request):
    repository: Repository = request.app["repository"]
    require_user(request)
    asset = _find_asset(repository, request.match_info["id"])
    if asset is None:
        raise web.HTTPNotFound()
    _, ann = _asset_paths(asset)
    if not ann.exists():
        raise web.HTTPNotFound()
    return web.Response(
        body=ann.read_bytes(),
        headers={"Cache-Control": "no-cache"},
        content_type="application/json",
    )


def register_routes(app: web.Application) -> None:
    app.router.add_get("/api/fuck/assets", handle_list_assets)
    app.router.add_post("/api/fuck/assets", handle_create_asset)
    app.router.add_post("/api/fuck/fetch-url", handle_fetch_url)
    app.router.add_delete("/api/fuck/assets/{id}", handle_delete_asset)
    app.router.add_patch("/api/fuck/assets/{id}", handle_patch_asset)
    app.router.add_get("/api/fuck/assets/{id}/media", handle_get_asset_media)
    app.router.add_get("/api/fuck/assets/{id}/data", handle_get_asset_data)
