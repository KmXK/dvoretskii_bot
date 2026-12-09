"""HTTP endpoints for casino."""
import datetime
import hashlib
import logging
import secrets
import time as _time
from os import environ

from aiohttp import web

from steward.api.auth import session_user_id
from steward.casino.achievements import achievements_for
from steward.data.repository import Repository
from steward.metrics.base import MetricsEngine, first_value

logger = logging.getLogger(__name__)


CASINO_GAME_IDS = {"slots", "coinflip", "roulette", "slots5x5", "rocket"}


_CASINO_STATS_GAME_IDS = CASINO_GAME_IDS | {"race", "chess", "checkers"}


CASINO_INITIAL_BALANCE = 100


CASINO_DAILY_BONUS = 50


CASINO_BIRTHDAY_BONUS = 500


CASINO_BONUS_COOLDOWN = 86400


def _user_birthday(repository: Repository, user) -> tuple[int, int] | None:
    """Лучший фаззи-матч ДР для юзера: ищем Birthday по username/first_name/
    stand_name/stand_aliases только в чатах, где юзер участвует. Возвращает
    (day, month) или None."""
    if user is None:
        return None
    candidates: list[str] = []
    if user.username:
        candidates.append(user.username.strip().lower())
    if user.first_name:
        candidates.append(user.first_name.strip().lower())
    if user.stand_name:
        candidates.append(user.stand_name.strip().lower())
    for a in user.stand_aliases or ():
        if a:
            candidates.append(a.strip().lower())
    if not candidates:
        return None
    user_chats = set(user.chat_ids or ())
    for b in repository.db.birthdays:
        if b.chat_id not in user_chats:
            continue
        name = (b.name or "").strip().lower()
        if not name:
            continue
        if any(name == c or name.startswith(c + " ") or c in name.split() for c in candidates):
            return (b.day, b.month)
    return None


CASINO_MAX_BET = {"slots": 10, "coinflip": 50, "roulette": 50, "slots5x5": 10, "rocket": 50}


CASINO_MAX_WIN = {"slots": 1500, "coinflip": 95, "roulette": 1800, "slots5x5": 5000, "rocket": 5000}


CASINO_SESSION_TTL = 86400


CASINO_SPIN_COOLDOWN = 1.5


_casino_sessions: dict[str, dict] = {}


_casino_last_spin: dict[str, float] = {}


def _casino_session_from_cookie(request: web.Request) -> dict | None:
    sid = request.cookies.get("casino_sid")
    if not sid:
        return None
    sess = _casino_sessions.get(sid)
    if not sess:
        return None
    if _time.time() - sess["ts"] > CASINO_SESSION_TTL:
        _casino_sessions.pop(sid, None)
        return None
    return sess


def _find_user(repository: Repository, uid: int):
    return next((u for u in repository.db.users if u.id == uid), None)


def _get_or_create_user(repository: Repository, uid: int, username: str = ""):
    user = _find_user(repository, uid)
    if user is None:
        from steward.data.models.user import User
        user = User(uid, username or None)
        repository.db.users.append(user)
    return user


async def handle_casino_session(request: web.Request):
    try:
        uid = session_user_id(request)
        if uid is None:
            return web.json_response({"error": "unauthorized"}, status=401)
        repository: Repository = request.app["repository"]
        existing_user = _find_user(repository, uid)
        user_id = str(uid)
        user_name = (existing_user.username if existing_user else "") or ""

        old_sid = request.cookies.get("casino_sid")
        if old_sid:
            _casino_sessions.pop(old_sid, None)

        sid = secrets.token_urlsafe(48)
        token = secrets.token_urlsafe(32)
        _casino_sessions[sid] = {"user_id": user_id, "user_name": user_name, "token": token, "ts": _time.time()}

        user = existing_user
        data = {
            "monkeys": user.monkeys if user else CASINO_INITIAL_BALANCE,
            "lastBonusClaim": user.casino_last_bonus if user else 0,
            "token": token,
        }
        resp = web.json_response(data)
        resp.set_cookie(
            "casino_sid", sid,
            max_age=CASINO_SESSION_TTL,
            httponly=True,
            secure=True,
            samesite="Lax",
            path="/api/casino",
        )
        return resp
    except Exception:
        logger.exception("casino session error")
        return web.json_response({"error": "bad request"}, status=400)


async def handle_casino_balance(request: web.Request):
    sess = _casino_session_from_cookie(request)
    if not sess:
        return web.json_response({"error": "unauthorized"}, status=401)
    repository: Repository = request.app["repository"]
    uid = int(sess["user_id"])
    user = _find_user(repository, uid)
    if not user:
        return web.json_response({"monkeys": CASINO_INITIAL_BALANCE, "lastBonusClaim": 0})
    return web.json_response({
        "monkeys": user.monkeys,
        "lastBonusClaim": user.casino_last_bonus,
    })


async def handle_casino_event(request: web.Request):
    sess = _casino_session_from_cookie(request)
    if not sess:
        return web.json_response({"error": "unauthorized"}, status=401)
    repository: Repository = request.app["repository"]
    metrics: MetricsEngine = request.app["metrics"]
    try:
        body = await request.json()
        user_id = sess["user_id"]
        user_name = sess["user_name"]
        game = str(body["game"])
        bet = int(body.get("bet", 0))
        win = int(body.get("win", 0))
        token = str(body.get("token", ""))

        if game not in CASINO_GAME_IDS:
            return web.json_response({"error": "unknown game"}, status=400)

        if token != sess.get("token", ""):
            return web.json_response({"error": "invalid token"}, status=403)

        now = _time.time()
        last = _casino_last_spin.get(user_id, 0)
        if now - last < CASINO_SPIN_COOLDOWN:
            return web.json_response({"error": "too fast"}, status=429)

        max_bet = CASINO_MAX_BET.get(game, 50)
        max_win = CASINO_MAX_WIN.get(game, 100)
        if bet < 0 or win < 0 or bet > max_bet or win > max_win:
            return web.json_response({"error": "invalid bet/win"}, status=400)

        user = _get_or_create_user(repository, int(user_id), user_name)
        if bet > user.monkeys:
            return web.json_response({"error": "insufficient balance"}, status=400)
        delta = win - bet
        user.monkeys = max(0, user.monkeys + delta)
        _casino_last_spin[user_id] = now
        await repository.save()

        labels = {"user_id": user_id, "user_name": user_name, "game": game}
        result = "win" if win > 0 else "loss"
        metrics.inc("casino_games_total", {**labels, "result": result})
        if bet > 0:
            metrics.inc("casino_monkeys_bet_total", labels, bet)
        if win > 0:
            metrics.inc("casino_monkeys_won_total", labels, win)
        return web.json_response({"ok": True, "monkeys": user.monkeys})
    except Exception:
        logger.exception("casino event error")
        return web.json_response({"error": "bad request"}, status=400)


async def handle_casino_bonus(request: web.Request):
    sess = _casino_session_from_cookie(request)
    if not sess:
        return web.json_response({"error": "unauthorized"}, status=401)
    repository: Repository = request.app["repository"]
    metrics: MetricsEngine = request.app["metrics"]
    try:
        user_id = sess["user_id"]
        user_name = sess["user_name"]

        user = _get_or_create_user(repository, int(user_id), user_name)
        now = _time.time()
        if user.casino_last_bonus and now - user.casino_last_bonus < CASINO_BONUS_COOLDOWN:
            return web.json_response({"error": "cooldown", "monkeys": user.monkeys}, status=429)

        user.monkeys += CASINO_DAILY_BONUS
        user.casino_last_bonus = now
        metrics.inc("casino_bonus_total", {"user_id": user_id, "user_name": user_name}, CASINO_DAILY_BONUS)

        birthday_bonus = 0
        bday = _user_birthday(repository, user)
        if bday is not None:
            today = datetime.datetime.now()
            if (bday[0], bday[1]) == (today.day, today.month) and user.casino_last_birthday_bonus_year != today.year:
                user.monkeys += CASINO_BIRTHDAY_BONUS
                user.casino_last_birthday_bonus_year = today.year
                birthday_bonus = CASINO_BIRTHDAY_BONUS
                metrics.inc(
                    "casino_bonus_total",
                    {"user_id": user_id, "user_name": user_name, "kind": "birthday"},
                    CASINO_BIRTHDAY_BONUS,
                )

        await repository.save()
        return web.json_response({
            "ok": True,
            "monkeys": user.monkeys,
            "lastBonusClaim": user.casino_last_bonus,
            "birthdayBonus": birthday_bonus,
        })
    except Exception:
        logger.exception("casino bonus error")
        return web.json_response({"error": "bad request"}, status=400)


async def handle_casino_stats(request: web.Request):
    sess = _casino_session_from_cookie(request)
    if not sess:
        return web.json_response({"error": "unauthorized"}, status=401)
    metrics: MetricsEngine = request.app["metrics"]
    user_id = sess["user_id"]

    try:
        def pq(metric, **flt):
            flt["user_id"] = user_id
            lf = ", ".join(f'{k}="{v}"' for k, v in flt.items())
            return f"sum(increase({metric}{{{lf}}}[365d]))"

        games_won_s = await metrics.query(pq("casino_games_total", result="win"))
        games_lost_s = await metrics.query(pq("casino_games_total", result="loss"))
        won_s = await metrics.query(pq("casino_monkeys_won_total"))
        bet_s = await metrics.query(pq("casino_monkeys_bet_total"))
        bonus_s = await metrics.query(pq("casino_bonus_total"))

        per_game = []
        for gid in sorted(_CASINO_STATS_GAME_IDS):
            gw = first_value(await metrics.query(pq("casino_games_total", game=gid, result="win")))
            gl = first_value(await metrics.query(pq("casino_games_total", game=gid, result="loss")))
            gmon = first_value(await metrics.query(pq("casino_monkeys_won_total", game=gid)))
            gbet = first_value(await metrics.query(pq("casino_monkeys_bet_total", game=gid)))
            if gw + gl > 0:
                per_game.append({"game": gid, "gamesWon": gw, "gamesLost": gl, "won": gmon, "bet": gbet})

        chess_games = next((g for g in per_game if g["game"] == "chess"), None)
        checkers_games = next((g for g in per_game if g["game"] == "checkers"), None)
        chess_total = (chess_games["gamesWon"] + chess_games["gamesLost"]) if chess_games else 0
        checkers_total = (checkers_games["gamesWon"] + checkers_games["gamesLost"]) if checkers_games else 0
        total_wins = first_value(games_won_s)
        total_losses = first_value(games_lost_s)
        total_games = total_wins + total_losses

        return web.json_response({
            "gamesWon": total_wins,
            "gamesLost": total_losses,
            "won": first_value(won_s),
            "bet": first_value(bet_s),
            "bonus": first_value(bonus_s),
            "games": per_game,
            "boardgames": {
                "matches": chess_total + checkers_total,
                "wins": (chess_games["gamesWon"] if chess_games else 0) + (checkers_games["gamesWon"] if checkers_games else 0),
                "chessMatches": chess_total,
                "chessWins": chess_games["gamesWon"] if chess_games else 0,
                "checkersMatches": checkers_total,
                "checkersWins": checkers_games["gamesWon"] if checkers_games else 0,
            },
            "achievements": achievements_for(
                total_games,
                total_wins,
                chess_total,
                checkers_total,
            ),
        })
    except Exception:
        logger.exception("casino stats error")
        return web.json_response({
            "gamesWon": 0, "gamesLost": 0, "won": 0, "bet": 0, "bonus": 0, "games": [],
            "boardgames": {
                "matches": 0,
                "wins": 0,
                "chessMatches": 0,
                "chessWins": 0,
                "checkersMatches": 0,
                "checkersWins": 0,
            },
            "achievements": [],
        })


ROCKET_SEED_TTL = 14400


def _get_rocket_seed():
    period = int(_time.time() / ROCKET_SEED_TTL)
    bot_token = environ.get("TELEGRAM_BOT_TOKEN", "default")
    return hashlib.sha256(f"rocket:{bot_token}:{period}".encode()).hexdigest()


async def handle_rocket_init(request: web.Request):
    sess = _casino_session_from_cookie(request)
    if not sess:
        return web.json_response({"error": "unauthorized"}, status=401)
    repository: Repository = request.app["repository"]
    uid = int(sess["user_id"])
    user = _find_user(repository, uid)
    return web.json_response({
        "seed": _get_rocket_seed(),
        "serverTime": _time.time() * 1000,
        "monkeys": user.monkeys if user else CASINO_INITIAL_BALANCE,
    })


RACE_SEED_TTL = 14400


RACE_CYCLE = 15


RACE_BET_PHASE = 7


RACE_RUN_PHASE = 5


RACE_MAX_BET = 50


RACE_MONKEYS = [
    {"name": "Бананчик", "emoji": "🍌", "weight": 30, "mult": 2.8},
    {"name": "Кокос", "emoji": "🥥", "weight": 25, "mult": 3.4},
    {"name": "Шимпа", "emoji": "🐒", "weight": 20, "mult": 4.2},
    {"name": "Горилла", "emoji": "🦍", "weight": 13, "mult": 6.5},
    {"name": "Мандарин", "emoji": "🍊", "weight": 8, "mult": 10.0},
    {"name": "Кинг-Конг", "emoji": "👑", "weight": 4, "mult": 20.0},
]


RACE_TOTAL_WEIGHT = sum(m["weight"] for m in RACE_MONKEYS)


_race_bets: dict[tuple[int, int], list[dict]] = {}


_race_settled: set[tuple[int, int]] = set()


def _imul(a: int, b: int) -> int:
    return ((a & 0xFFFFFFFF) * (b & 0xFFFFFFFF)) & 0xFFFFFFFF


def _cyrb53(s: str, seed: int = 0) -> int:
    h1 = (0xDEADBEEF ^ seed) & 0xFFFFFFFF
    h2 = (0x41C6CE57 ^ seed) & 0xFFFFFFFF
    for ch in s:
        c = ord(ch)
        h1 = _imul(h1 ^ c, 2654435761)
        h2 = _imul(h2 ^ c, 1597334677)
    h1 = _imul(h1 ^ (h1 >> 16), 2246822507)
    h1 = (h1 ^ _imul(h2 ^ (h2 >> 16), 3266489909)) & 0xFFFFFFFF
    h2 = _imul(h2 ^ (h2 >> 16), 2246822507)
    h2 = (h2 ^ _imul(h1 ^ (h1 >> 16), 3266489909)) & 0xFFFFFFFF
    return (2097151 & h2) * 4294967296 + h1


def _get_race_seed(period: int) -> str:
    bot_token = environ.get("TELEGRAM_BOT_TOKEN", "default")
    return hashlib.sha256(f"race:{bot_token}:{period}".encode()).hexdigest()


def _race_info(now_s: float):
    period = int(now_s / RACE_SEED_TTL)
    period_start = period * RACE_SEED_TTL
    seed = _get_race_seed(period)
    elapsed = now_s - period_start
    round_num = int(elapsed / RACE_CYCLE)
    offset = elapsed - round_num * RACE_CYCLE
    if offset < RACE_BET_PHASE:
        phase = "betting"
    elif offset < RACE_BET_PHASE + RACE_RUN_PHASE:
        phase = "racing"
    else:
        phase = "result"
    return period, seed, round_num, phase, offset


def _race_winner(seed: str, round_num: int) -> int:
    h = _cyrb53(f"{seed}:{round_num}:race")
    r = h % RACE_TOTAL_WEIGHT
    for i, m in enumerate(RACE_MONKEYS):
        r -= m["weight"]
        if r < 0:
            return i
    return 0


def _settle_past_races(repository: Repository, metrics: MetricsEngine) -> bool:
    now_s = _time.time()
    cur_period, _, cur_round, _, _ = _race_info(now_s)
    cur_key = (cur_period, cur_round)
    changed = False
    for key in list(_race_bets.keys()):
        if key == cur_key or key in _race_settled:
            continue
        bet_period, bet_round = key
        round_end = bet_period * RACE_SEED_TTL + (bet_round + 1) * RACE_CYCLE
        if now_s < round_end:
            continue
        _race_settled.add(key)
        bets = _race_bets.pop(key, [])
        if not bets:
            continue
        bet_seed = _get_race_seed(bet_period)
        winner_idx = _race_winner(bet_seed, bet_round)
        mult = RACE_MONKEYS[winner_idx]["mult"]
        for be in bets:
            uid = int(be["user_id"])
            user = _find_user(repository, uid)
            if not user:
                continue
            labels = {"user_id": be["user_id"], "user_name": be["user_name"], "game": "race"}
            metrics.inc("casino_monkeys_bet_total", labels, be["amount"])
            if be["monkey_idx"] == winner_idx:
                win = int(be["amount"] * mult)
                user.monkeys += win
                metrics.inc("casino_games_total", {**labels, "result": "win"})
                metrics.inc("casino_monkeys_won_total", labels, win)
            else:
                metrics.inc("casino_games_total", {**labels, "result": "loss"})
        changed = True
    if len(_race_settled) > 300:
        to_remove = sorted(_race_settled)[:len(_race_settled) - 100]
        for r in to_remove:
            _race_settled.discard(r)
    return changed


async def handle_race_init(request: web.Request):
    sess = _casino_session_from_cookie(request)
    if not sess:
        return web.json_response({"error": "unauthorized"}, status=401)
    repository: Repository = request.app["repository"]
    metrics: MetricsEngine = request.app["metrics"]
    uid = int(sess["user_id"])
    if _settle_past_races(repository, metrics):
        await repository.save()
    user = _find_user(repository, uid)
    now_s = _time.time()
    _, seed, _, _, _ = _race_info(now_s)
    return web.json_response({
        "seed": seed,
        "serverTime": now_s * 1000,
        "monkeys": user.monkeys if user else CASINO_INITIAL_BALANCE,
    })


async def handle_race_bet(request: web.Request):
    sess = _casino_session_from_cookie(request)
    if not sess:
        return web.json_response({"error": "unauthorized"}, status=401)
    repository: Repository = request.app["repository"]
    metrics: MetricsEngine = request.app["metrics"]
    try:
        body = await request.json()
        user_id = sess["user_id"]
        user_name = sess["user_name"]
        monkey_idx = int(body.get("monkeyIdx", -1))
        amount = int(body.get("amount", 0))
        if monkey_idx < 0 or monkey_idx >= len(RACE_MONKEYS):
            return web.json_response({"error": "invalid monkey"}, status=400)
        if amount not in (5, 10, 25, 50):
            return web.json_response({"error": "invalid amount"}, status=400)
        now_s = _time.time()
        period, _, round_num, phase, _ = _race_info(now_s)
        if phase != "betting":
            return web.json_response({"error": "betting closed"}, status=400)
        _settle_past_races(repository, metrics)
        key = (period, round_num)
        round_bets = _race_bets.get(key, [])
        if any(b["user_id"] == user_id for b in round_bets):
            return web.json_response({"error": "already bet"}, status=400)
        user = _get_or_create_user(repository, int(user_id), user_name)
        if amount > user.monkeys:
            return web.json_response({"error": "insufficient balance"}, status=400)
        user.monkeys -= amount
        bet_entry = {
            "user_id": user_id,
            "user_name": user_name,
            "monkey_idx": monkey_idx,
            "amount": amount,
        }
        if key not in _race_bets:
            _race_bets[key] = []
        _race_bets[key].append(bet_entry)
        await repository.save()
        return web.json_response({
            "ok": True,
            "monkeys": user.monkeys,
            "bets": _race_bets.get(key, []),
            "round": round_num,
        })
    except Exception:
        logger.exception("race bet error")
        return web.json_response({"error": "bad request"}, status=400)


async def handle_race_bets(request: web.Request):
    sess = _casino_session_from_cookie(request)
    if not sess:
        return web.json_response({"error": "unauthorized"}, status=401)
    repository: Repository = request.app["repository"]
    metrics: MetricsEngine = request.app["metrics"]
    uid = int(sess["user_id"])
    if _settle_past_races(repository, metrics):
        await repository.save()
    now_s = _time.time()
    period, _, round_num, phase, offset = _race_info(now_s)
    key = (period, round_num)
    bets = _race_bets.get(key, [])
    user = _find_user(repository, uid)
    return web.json_response({
        "round": round_num,
        "phase": phase,
        "offset": offset * 1000,
        "bets": bets,
        "monkeys": user.monkeys if user else CASINO_INITIAL_BALANCE,
    })


def register_routes(app):
    app.router.add_post("/api/casino/session", handle_casino_session)
    app.router.add_get("/api/casino/balance", handle_casino_balance)
    app.router.add_post("/api/casino/event", handle_casino_event)
    app.router.add_post("/api/casino/bonus", handle_casino_bonus)
    app.router.add_get("/api/casino/stats", handle_casino_stats)
    app.router.add_get("/api/casino/rocket/init", handle_rocket_init)
    app.router.add_get("/api/casino/race/init", handle_race_init)
    app.router.add_post("/api/casino/race/bet", handle_race_bet)
    app.router.add_get("/api/casino/race/bets", handle_race_bets)
