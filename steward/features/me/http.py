"""HTTP endpoints for me."""
import datetime
from datetime import timedelta

from aiohttp import web

from steward.api.auth import session_user_id
from steward.data.repository import Repository
from steward.metrics.base import MetricsEngine, first_value

MSK = datetime.timezone(timedelta(hours=3))


WEEKDAYS = ["Пн", "Вт", "Ср", "Чт", "Пт", "Сб", "Вс"]


def _period_range(period: str) -> str:
    now = datetime.datetime.now(MSK)
    if period == "week":
        monday = now - timedelta(days=now.weekday())
        start = monday.replace(hour=0, minute=0, second=0, microsecond=0)
    elif period == "month":
        start = now.replace(day=1, hour=0, minute=0, second=0, microsecond=0)
    else:
        start = now.replace(hour=0, minute=0, second=0, microsecond=0)
    return f"{max(int((now - start).total_seconds()), 60)}s"


def _user_promql(metric: str, user_id: str, range_str: str, **filters) -> str:
    filters["user_id"] = user_id
    label_filter = ", ".join(f'{k}="{v}"' for k, v in filters.items())
    return f"sum(increase({metric}{{{label_filter}}}[{range_str}]))"


async def _query_stats(metrics: MetricsEngine, user_id: str, range_str: str) -> dict:
    msgs, reacts, vids = (
        await metrics.query(_user_promql("bot_messages_total", user_id, range_str, action_type="chat")),
        await metrics.query(_user_promql("bot_messages_total", user_id, range_str, action_type="reaction")),
        await metrics.query(_user_promql("bot_downloads_total", user_id, range_str)),
    )
    return {
        "messages": first_value(msgs),
        "reactions": first_value(reacts),
        "videos": first_value(vids),
    }


async def handle_profile(request: web.Request):
    repository: Repository = request.app["repository"]
    metrics: MetricsEngine = request.app["metrics"]
    if int(request.match_info["user_id"]) != session_user_id(request):
        return web.json_response({"error": "forbidden"}, status=403)
    user_id = request.match_info["user_id"]
    period = request.query.get("period", "day")

    rewards_map = {r.id: r for r in repository.db.rewards}
    users_map = {u.id: u for u in repository.db.users}
    profile_user = users_map.get(int(user_id))

    def _reward_holder_name(reward) -> str | None:
        if not reward.dynamic_key:
            return None
        holder = next(
            (u for u in repository.db.users if reward.id in (u.reward_ids or [])),
            None,
        )
        if holder is None:
            return None
        return f"@{holder.username}" if holder.username else str(holder.id)

    user_rewards = [
        {
            "id": r.id,
            "name": r.name,
            "emoji": r.emoji,
            "description": r.description,
            "custom_emoji_id": r.custom_emoji_id,
            "dynamic_key": r.dynamic_key,
            "holder": _reward_holder_name(r),
        }
        for rid in (profile_user.reward_ids if profile_user else [])
        if (r := rewards_map.get(rid)) is not None
    ]

    stats = await _query_stats(metrics, user_id, _period_range(period))
    stand = None
    if (
        profile_user is not None
        and profile_user.stand_name
        and profile_user.stand_description
    ):
        stand = {
            "name": profile_user.stand_name,
            "description": profile_user.stand_description,
        }

    return web.json_response({
        "rewards": user_rewards,
        "stats": stats,
        "stand": stand,
        "pet": home.pets[home.favorite].name if (home := repository.db.pet_homes.get(user_id)) and home.pets else None,
    })


async def handle_profile_history(request: web.Request):
    metrics: MetricsEngine = request.app["metrics"]
    if int(request.match_info["user_id"]) != session_user_id(request):
        return web.json_response({"error": "forbidden"}, status=403)
    user_id = request.match_info["user_id"]
    period = request.query.get("period", "day")

    now = datetime.datetime.now(MSK)
    days_count = 30 if period == "month" else 7
    history = []

    for days_ago in range(days_count - 1, -1, -1):
        day = now - timedelta(days=days_ago)
        day_start = day.replace(hour=0, minute=0, second=0, microsecond=0)
        if days_ago == 0:
            range_str = f"{max(int((now - day_start).total_seconds()), 60)}s"
            offset_str = ""
        else:
            range_str = "86400s"
            offset_str = f"{days_ago * 86400}s"

        def build(metric, offset, r=range_str, **flt):
            flt["user_id"] = user_id
            lf = ", ".join(f'{k}="{v}"' for k, v in flt.items())
            off = f" offset {offset}" if offset else ""
            return f"sum(increase({metric}{{{lf}}}[{r}]{off}))"

        msgs = await metrics.query(build("bot_messages_total", offset_str, action_type="chat"))
        reacts = await metrics.query(build("bot_messages_total", offset_str, action_type="reaction"))
        vids = await metrics.query(build("bot_downloads_total", offset_str))

        label = day_start.strftime("%d.%m") if period == "month" else WEEKDAYS[day_start.weekday()]

        history.append({
            "label": label,
            "messages": first_value(msgs),
            "reactions": first_value(reacts),
            "videos": first_value(vids),
        })

    return web.json_response(history)


async def handle_user_chats(request: web.Request):
    repository: Repository = request.app["repository"]
    if int(request.match_info["user_id"]) != session_user_id(request):
        return web.json_response({"error": "forbidden"}, status=403)
    user_id = int(request.match_info["user_id"])

    user = next((u for u in repository.db.users if u.id == user_id), None)
    if not user:
        return web.json_response({"chats": []})

    chat_ids = getattr(user, 'chat_ids', []) or []
    chats_map = {c.id: c for c in repository.db.chats}
    result = []
    for cid in chat_ids:
        chat = chats_map.get(cid)
        if chat:
            result.append({"id": chat.id, "name": chat.name})

    return web.json_response({"chats": result})


def register_routes(app):
    app.router.add_get("/api/profile/{user_id}", handle_profile)
    app.router.add_get("/api/profile/{user_id}/history", handle_profile_history)
    app.router.add_get("/api/user/{user_id}/chats", handle_user_chats)
