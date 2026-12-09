"""HTTP endpoints for remind."""
import datetime

from aiohttp import web

from steward.api.auth import session_user_id
from steward.data.repository import Repository
from steward.delayed_action.reminder import (
    CompletedReminder,
    ReminderDelayedAction,
    ReminderGenerator,
)
from steward.helpers.reminder_request import next_reminder_id
from steward.helpers.reminder_time import MINSK, parse_reminder_time


def _serialize_reminder(r: ReminderDelayedAction, chats_map: dict) -> dict:
    gen = r.generator
    next_fire = gen.next_fire.astimezone(MINSK)
    chat_name = chats_map.get(r.chat_id, {}).get("name", str(r.chat_id))
    result = {
        "id": r.id,
        "chat_id": r.chat_id,
        "chat_name": chat_name,
        "user_id": r.user_id,
        "text": r.text,
        "next_fire": next_fire.isoformat(),
        "next_fire_fmt": next_fire.strftime("%d.%m.%Y %H:%M"),
        "created_at": r.created_at.isoformat(),
    }
    if gen.interval_seconds:
        result["interval_seconds"] = gen.interval_seconds
        result["repeat_remaining"] = gen.repeat_remaining
    if gen.days:
        result["days"] = gen.days
    return result


def _serialize_completed(r: CompletedReminder, chats_map: dict) -> dict:
    chat_name = chats_map.get(r.chat_id, {}).get("name", str(r.chat_id))
    completed = r.completed_at.astimezone(MINSK)
    return {
        "id": r.id,
        "chat_id": r.chat_id,
        "chat_name": chat_name,
        "text": r.text,
        "completed_at": completed.isoformat(),
        "completed_at_fmt": completed.strftime("%d.%m.%Y %H:%M"),
        "fired_count": r.fired_count,
    }


async def handle_reminders(request: web.Request):
    repository: Repository = request.app["repository"]
    if int(request.match_info["user_id"]) != session_user_id(request):
        return web.json_response({"error": "forbidden"}, status=403)
    user_id = int(request.match_info["user_id"])
    chats_map = {c.id: {"name": c.name} for c in repository.db.chats}

    active = sorted(
        [a for a in repository.db.delayed_actions
         if isinstance(a, ReminderDelayedAction) and a.user_id == user_id],
        key=lambda r: r.generator.next_fire,
    )
    completed = sorted(
        [r for r in repository.db.completed_reminders if r.user_id == user_id],
        key=lambda r: r.completed_at,
        reverse=True,
    )[:50]

    return web.json_response({
        "active": [_serialize_reminder(r, chats_map) for r in active],
        "completed": [_serialize_completed(r, chats_map) for r in completed],
    })


async def handle_reminder_create(request: web.Request):
    repository: Repository = request.app["repository"]
    body = await request.json()

    user_id = session_user_id(request) or 0
    chat_id = int(body.get("chat_id", 0))
    text = str(body.get("text", "")).strip()
    time_str = str(body.get("time", "")).strip()
    repeat = body.get("repeat")
    days = body.get("days")

    if not user_id or not chat_id:
        return web.json_response({"error": "user_id and chat_id required"}, status=400)
    if not text:
        return web.json_response({"error": "text is required"}, status=400)
    if not time_str:
        return web.json_response({"error": "time is required"}, status=400)

    now = datetime.datetime.now(datetime.timezone.utc)
    try:
        next_fire, interval_seconds, rest = parse_reminder_time(time_str, now)
        if rest:
            raise ValueError("В поле времени укажи только дату, время или интервал.")
    except ValueError as exc:
        return web.json_response({"error": str(exc)}, status=400)

    has_repeat = repeat is not None or bool(days)
    if has_repeat and not interval_seconds:
        return web.json_response({"error": "Для повтора укажи интервал или время суток."}, status=400)
    if days and (not isinstance(days, list) or any(type(day) is not int or not 0 <= day <= 6 for day in days)):
        return web.json_response({"error": "Проверь дни недели."}, status=400)
    repeat_remaining = None
    if repeat is not None and repeat != "*":
        try:
            repeat_remaining = int(str(repeat))
            if repeat_remaining <= 0:
                raise ValueError
        except ValueError:
            return web.json_response({"error": "Укажи положительное число повторов."}, status=400)

    generator = ReminderGenerator(
        next_fire=next_fire,
        interval_seconds=interval_seconds if has_repeat else None,
        repeat_remaining=repeat_remaining,
        days=days if has_repeat else None,
    )
    generator.skip_to_allowed_day()

    next_id = next_reminder_id(repository.db.delayed_actions, repository.db.completed_reminders)
    reminder = ReminderDelayedAction(
        id=int(next_id),
        chat_id=chat_id,
        user_id=user_id,
        text=text,
        created_at=now,
        generator=generator,
    )

    repository.db.delayed_actions.append(reminder)
    await repository.save()

    chats_map = {c.id: {"name": c.name} for c in repository.db.chats}
    return web.json_response(_serialize_reminder(reminder, chats_map), status=201)


async def handle_reminder_delete(request: web.Request):
    repository: Repository = request.app["repository"]
    reminder_id = int(request.match_info["id"])
    user_id = session_user_id(request) or 0

    reminder = next(
        (a for a in repository.db.delayed_actions
         if isinstance(a, ReminderDelayedAction) and a.id == reminder_id and a.user_id == user_id),
        None,
    )
    if not reminder:
        return web.json_response({"error": "not found"}, status=404)

    repository.db.delayed_actions.remove(reminder)
    await repository.save()
    return web.json_response({"ok": True})


async def handle_reminder_update(request: web.Request):
    repository: Repository = request.app["repository"]
    reminder_id = int(request.match_info["id"])
    body = await request.json()
    user_id = session_user_id(request) or 0
    new_text = str(body.get("text", "")).strip()

    if not new_text:
        return web.json_response({"error": "text is required"}, status=400)

    reminder = next(
        (a for a in repository.db.delayed_actions
         if isinstance(a, ReminderDelayedAction) and a.id == reminder_id and a.user_id == user_id),
        None,
    )
    if not reminder:
        return web.json_response({"error": "not found"}, status=404)

    reminder.text = new_text
    await repository.save()

    chats_map = {c.id: {"name": c.name} for c in repository.db.chats}
    return web.json_response(_serialize_reminder(reminder, chats_map))


def register_routes(app):
    app.router.add_get("/api/reminders/{user_id}", handle_reminders)
    app.router.add_post("/api/reminders", handle_reminder_create)
    app.router.add_delete("/api/reminders/{id}", handle_reminder_delete)
    app.router.add_patch("/api/reminders/{id}", handle_reminder_update)
