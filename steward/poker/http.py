"""HTTP endpoints for poker."""

from aiohttp import web

from steward.framework import text as tg_text
from steward.framework.invitations import RoomInvitations

from steward.api.auth import session_user_id
from steward.metrics.base import MetricsEngine, first_value
from steward.poker.room_manager import _manager as poker_manager
from steward.poker.room_manager import poker_ws_handler

async def handle_poker_stats(request: web.Request):
    metrics: MetricsEngine = request.app["metrics"]
    if int(request.match_info["user_id"]) != session_user_id(request):
        return web.json_response({"error": "forbidden"}, status=403)
    user_id = request.match_info["user_id"]

    try:
        def pq(metric, **flt):
            flt["user_id"] = user_id
            lf = ", ".join(f'{k}="{v}"' for k, v in flt.items())
            return f"sum(increase({metric}{{{lf}}}[365d]))"

        hands_s = await metrics.query(pq("poker_hands_total"))
        hands_won_s = await metrics.query(pq("poker_hands_total", result="win"))
        hands_fold_s = await metrics.query(pq("poker_hands_total", result="fold"))
        hands_lost_s = await metrics.query(pq("poker_hands_total", result="loss"))
        games_s = await metrics.query(pq("poker_games_total"))
        games_won_s = await metrics.query(pq("poker_games_won_total"))
        chips_won_s = await metrics.query(pq("poker_chips_won_total"))
        chips_lost_s = await metrics.query(pq("poker_chips_lost_total"))

        combo_names = [
            "High Card", "Pair", "Two Pair", "Three of a Kind",
            "Straight", "Flush", "Full House", "Four of a Kind", "Straight Flush",
        ]
        combos = []
        for cn in combo_names:
            collected_s = await metrics.query(pq("poker_combinations_total", combination=cn))
            won_s = await metrics.query(pq("poker_combinations_won_total", combination=cn))
            collected = first_value(collected_s)
            won = first_value(won_s)
            if collected > 0:
                combos.append({"name": cn, "collected": collected, "won": won})

        combos.sort(key=lambda x: x["collected"], reverse=True)

        return web.json_response({
            "hands": first_value(hands_s),
            "handsWon": first_value(hands_won_s),
            "handsFolded": first_value(hands_fold_s),
            "handsLost": first_value(hands_lost_s),
            "games": first_value(games_s),
            "gamesWon": first_value(games_won_s),
            "chipsWon": first_value(chips_won_s),
            "chipsLost": first_value(chips_lost_s),
            "combos": combos,
        })
    except Exception:
        return web.json_response({
            "hands": 0, "handsWon": 0, "handsFolded": 0, "handsLost": 0,
            "games": 0, "gamesWon": 0, "chipsWon": 0, "chipsLost": 0, "combos": [],
        })


INVITATIONS = web.AppKey("poker_invitations", RoomInvitations)


async def handle_poker_invite(request: web.Request):
    bot = request.app.get("bot")
    if not bot:
        return web.json_response({"error": "Bot not available"}, status=503)

    body = await request.json()
    chat_ids = body.get("chatIds", [])
    room_name = str(body.get("roomName", "Poker Room"))
    room_id = str(body.get("roomId", ""))
    player_count = int(body.get("playerCount", 1))
    max_players = int(body.get("maxPlayers", 8))
    creator_name = str(body.get("creatorName", "Someone"))

    if not chat_ids or not room_id:
        return web.json_response({"error": "chatIds and roomId required"}, status=400)

    text = tg_text.join(
        "🃏 ", tg_text.bold("Poker — " + room_name), "\n\n",
        f"👤 {creator_name} invites you to play!\n"
        f"👥 Players: {player_count}/{max_players}",
    )

    count = await request.app[INVITATIONS].send(room_id, chat_ids, text)
    return web.json_response({"sent": count})


async def handle_poker_invite_update(request: web.Request):
    bot = request.app.get("bot")
    if not bot:
        return web.json_response({"error": "Bot not available"}, status=503)

    body = await request.json()
    room_id = str(body.get("roomId", ""))
    room_name = str(body.get("roomName", "Poker Room"))
    player_count = int(body.get("playerCount", 1))
    max_players = int(body.get("maxPlayers", 8))

    text = tg_text.join(
        "🃏 ", tg_text.bold("Poker — " + room_name), "\n\n",
        f"👥 Players: {player_count}/{max_players}\n"
        f"{'🟢 Seats available!' if player_count < max_players else '🔴 Room full'}",
    )

    count = await request.app[INVITATIONS].update(room_id, text)
    return web.json_response({"updated": count})


async def handle_poker_invite_delete(request: web.Request):
    bot = request.app.get("bot")
    if not bot:
        return web.json_response({"error": "Bot not available"}, status=503)

    body = await request.json()
    room_id = str(body.get("roomId", ""))

    count = await request.app[INVITATIONS].delete(room_id)
    return web.json_response({"deleted": count})


def register_routes(app):
    app[INVITATIONS] = RoomInvitations(app.get("bot"), "🎮 Join Game")
    if app.get("bot"):
        poker_manager._on_room_cleanup = app[INVITATIONS].delete
    app.router.add_get("/api/poker/stats/{user_id}", handle_poker_stats)
    app.router.add_post("/api/poker/invite", handle_poker_invite)
    app.router.add_post("/api/poker/invite/update", handle_poker_invite_update)
    app.router.add_post("/api/poker/invite/delete", handle_poker_invite_delete)
    app.router.add_get("/ws/poker", poker_ws_handler)
