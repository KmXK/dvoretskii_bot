"""HTTP endpoints for birthday."""
from aiohttp import web

from steward.api.auth import require_user
from steward.data.chat_access import can_manage
from steward.data.models.birthday import Birthday
from steward.data.repository import Repository

MONTHS_RU = [
    "января", "февраля", "марта", "апреля", "мая", "июня",
    "июля", "августа", "сентября", "октября", "ноября", "декабря",
]


async def handle_birthdays(request: web.Request):
    repository: Repository = request.app["repository"]
    chat_id = int(request.query.get("chat_id", "0"))
    if chat_id:
        items = [b for b in repository.db.birthdays if b.chat_id == chat_id]
    else:
        items = list(repository.db.birthdays)

    items.sort(key=lambda b: (b.month, b.day))
    return web.json_response([
        {"name": b.name, "day": b.day, "month": b.month, "month_name": MONTHS_RU[b.month - 1], "chat_id": b.chat_id}
        for b in items
    ])


async def handle_birthday_create(request: web.Request):
    repository: Repository = request.app["repository"]
    body = await request.json()

    name = str(body.get("name", "")).strip()
    day = int(body.get("day", 0))
    month = int(body.get("month", 0))
    chat_id = int(body.get("chat_id", 0))

    if not name or not chat_id:
        return web.json_response({"error": "name and chat_id required"}, status=400)
    if not (1 <= day <= 31 and 1 <= month <= 12):
        return web.json_response({"error": "invalid date"}, status=400)

    existing = next(
        (b for b in repository.db.birthdays if b.name == name and b.chat_id == chat_id),
        None,
    )
    if existing:
        existing.day = day
        existing.month = month
    else:
        repository.db.birthdays.append(Birthday(name, day, month, chat_id))

    await repository.save()
    return web.json_response({
        "name": name, "day": day, "month": month,
        "month_name": MONTHS_RU[month - 1], "chat_id": chat_id,
    }, status=201)


async def handle_birthday_delete(request: web.Request):
    repository: Repository = request.app["repository"]
    body = await request.json()
    name = str(body.get("name", "")).strip()
    chat_id = int(body.get("chat_id", 0))

    if not await can_manage(repository, request.app.get("bot"), require_user(request), chat_id):
        raise web.HTTPForbidden()
    to_delete = next(
        (b for b in repository.db.birthdays if b.name == name and b.chat_id == chat_id),
        None,
    )
    if not to_delete:
        return web.json_response({"error": "not found"}, status=404)

    repository.db.birthdays.remove(to_delete)
    await repository.save()
    return web.json_response({"ok": True})


def register_routes(app):
    app.router.add_get("/api/birthdays", handle_birthdays)
    app.router.add_post("/api/birthdays", handle_birthday_create)
    app.router.add_delete("/api/birthdays", handle_birthday_delete)
