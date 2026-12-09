"""HTTP endpoints for feature_request."""
import datetime
import html
import logging

from aiohttp import web

from steward.api.auth import session_user_id
from steward.data.models.feature_request import (
    FeatureRequest,
    FeatureRequestStatus,
)
from steward.data.repository import Repository
from steward.features.feature_request.service import STATUS_LABELS, can_edit, set_status, set_vote
from steward.framework.text import send_text

logger = logging.getLogger(__name__)


def serialize_feature_request(fr, viewer_id: int | None = None):
    votes = fr.votes if fr.votes is not None else set()
    return {
        "id": fr.id,
        "text": fr.text,
        "author_id": fr.author_id,
        "author_name": fr.author_name,
        "status": int(fr.status),
        "creation_timestamp": fr.creation_timestamp,
        "priority": fr.priority,
        "notes": fr.notes,
        "votes_count": len(votes),
        "voted": viewer_id is not None and viewer_id in votes,
        "history": [
            {
                "status": int(c.status),
                "timestamp": c.timestamp,
            }
            for c in fr.history
        ],
    }


async def handle_feature_requests(request: web.Request):
    repository: Repository = request.app["repository"]
    viewer_id = session_user_id(request)
    return web.json_response(
        [serialize_feature_request(fr, viewer_id) for fr in repository.db.feature_requests]
    )


async def handle_feature_request_detail(request: web.Request):
    repository: Repository = request.app["repository"]
    fr_id = int(request.match_info["id"])

    if fr_id <= 0 or fr_id > len(repository.db.feature_requests):
        return web.json_response({"error": "not found"}, status=404)

    fr = repository.db.feature_requests[fr_id - 1]
    return web.json_response(serialize_feature_request(fr, session_user_id(request)))


async def handle_feature_request_update(request: web.Request):
    repository: Repository = request.app["repository"]
    bot = request.app.get("bot")
    fr_id = int(request.match_info["id"])

    if fr_id <= 0 or fr_id > len(repository.db.feature_requests):
        return web.json_response({"error": "not found"}, status=404)

    fr = repository.db.feature_requests[fr_id - 1]
    body = await request.json()

    # Управлять чужим fr может автор, носитель пермишена или глобал-админ
    # (has_permission уже пропускает админа). Проверяем по каждому полю.
    uid = session_user_id(request)

    if "status" in body and not can_edit(repository, fr, uid, "feature_request.status"):
        return web.json_response({"error": "forbidden"}, status=403)
    if "priority" in body and not can_edit(repository, fr, uid, "feature_request.priority"):
        return web.json_response({"error": "forbidden"}, status=403)
    if str(body.get("note", "")).strip() and not can_edit(repository, fr, uid, "feature_request.note"):
        return web.json_response({"error": "forbidden"}, status=403)

    changes: list[tuple[str, str]] = []

    status = None
    if "status" in body:
        try:
            status = FeatureRequestStatus(int(body["status"]))
        except (ValueError, TypeError, OverflowError):
            return web.json_response({"error": "invalid status"}, status=400)

    if "priority" in body:
        try:
            priority = int(body["priority"])
        except (ValueError, TypeError, OverflowError):
            priority = 0
        if not 1 <= priority <= 5:
            return web.json_response({"error": "priority must be 1-5"}, status=400)

    if status is not None and set_status(fr, status, uid or 0):
        changes.append(("Статус", STATUS_LABELS[status]))
    if "priority" in body:
        if fr.priority != priority:
            changes.append(("Приоритет", str(priority)))
            fr.priority = priority

    if "note" in body:
        note = str(body["note"]).strip()
        if note:
            fr.notes.append(note)
            changes.append(("Заметка от администратора", note))

    await repository.save()

    if bot and changes and fr.author_id:
        author = next((u for u in repository.db.users if u.id == fr.author_id), None)
        if (
            author
            and fr.author_id in (author.chat_ids or [])
            and getattr(author, "fr_notifications_enabled", True)
        ):
            preview = html.escape(fr.text)
            lines = [
                f"<b>Обновление фича-реквеста #{fr.id}</b>",
                f"<i>{preview}</i>",
                "",
            ]
            for field_name, value in changes:
                lines.append(f"<b>{html.escape(field_name)}:</b> {html.escape(value)}")
            try:
                await send_text(
                    bot, fr.author_id,
                    text="\n".join(lines),
                    html=True,
                )
            except Exception:
                logger.warning("Failed to notify FR author %s", fr.author_id, exc_info=True)

    return web.json_response(serialize_feature_request(fr, session_user_id(request)))


async def handle_feature_request_vote(request: web.Request):
    repository: Repository = request.app["repository"]
    fr_id = int(request.match_info["id"])

    if fr_id <= 0 or fr_id > len(repository.db.feature_requests):
        return web.json_response({"error": "not found"}, status=404)

    user_id = session_user_id(request)
    if user_id is None:
        return web.json_response({"error": "unauthorized"}, status=401)

    body = await request.json()
    fr = repository.db.feature_requests[fr_id - 1]
    set_vote(fr, user_id, bool(body.get("voted")))

    await repository.save()
    return web.json_response(serialize_feature_request(fr, user_id))


async def handle_feature_request_create(request: web.Request):
    repository: Repository = request.app["repository"]
    body = await request.json()

    text = str(body.get("text", "")).strip()
    if not text:
        return web.json_response({"error": "text is required"}, status=400)

    author_name = str(body.get("author_name", "Web")).strip()

    fr = FeatureRequest(
        id=len(repository.db.feature_requests) + 1,
        text=text,
        author_id=0,
        author_name=author_name,
        creation_timestamp=datetime.datetime.now().timestamp(),
        message_id=None,
        chat_id=None,
    )
    repository.db.feature_requests.append(fr)
    await repository.save()
    return web.json_response(
        serialize_feature_request(fr, session_user_id(request)), status=201
    )


def register_routes(app):
    app.router.add_get("/api/feature-requests", handle_feature_requests)
    app.router.add_post("/api/feature-requests", handle_feature_request_create)
    app.router.add_get("/api/feature-requests/{id}", handle_feature_request_detail)
    app.router.add_patch("/api/feature-requests/{id}", handle_feature_request_update)
    app.router.add_post("/api/feature-requests/{id}/vote", handle_feature_request_vote)
