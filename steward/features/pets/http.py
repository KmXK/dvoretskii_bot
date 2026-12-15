"""Private pet homes. Only a completed daily visit can change the balance in a player's favour."""
import asyncio
import io
import secrets
from copy import deepcopy
from dataclasses import asdict, dataclass
from datetime import datetime, timedelta, timezone
from time import monotonic, time

from aiohttp import web
from PIL import Image, UnidentifiedImageError
from telegram import InlineQueryResultCachedPhoto, InlineKeyboardButton, InlineKeyboardMarkup
from telegram.error import TelegramError

from steward.api.auth import require_user
from steward.data.models.pets import Pet, PetHome, Visit
from steward.data.models.reward import Reward
from steward.data.models.user import User
from steward.framework.collection import ListCollection
from steward.framework.share import prepare_share, upload_share_image
from . import links

PRICES = {"room": [0, 0, 30, 0, 25, 35], "rug": [0, 0, 0, 15, 20, 25], "toy": [0, 0, 10, 15, 0, 10, 15], "bow": [0, 0, 10, 15, 20]}
GUESTS = [
    ("Ириска", "Кто-то раскопал всю морковку. Улики торчат из-за ушка."),
    ("Бублик", "Во дворе была одна лужа. Бублик нашёл её шесть раз."),
    ("Слива", "Судя по следам, цветочный горшок напал первым."),
    ("Зефир", "Под кустом малины нашёлся чудесный тайный ход."),
    ("Плюша", "Мячик пришлось спасать из клумбы. И ещё раз из клумбы."),
    ("Персик", "Проверка дымохода прошла успешно. Дымоход чист."),
    ("Кнопка", "В прятках с одуванчиками победили одуванчики."),
    ("Трюфель", "Клад под сиренью оказался старым носком. Какая удача!"),
    ("Вафля", "На чердаке было столько пыли, что пришлось в ней поваляться."),
]


TIERS = [(60, range(9)), (26, range(9, 13)), (11, range(13, 16)), (3, range(16, 18))]


def delivery():
    roll = secrets.randbelow(100)
    for weight, coats in TIERS:
        if roll < weight:
            return Pet(secrets.choice(GUESTS)[0], secrets.randbelow(3), secrets.choice(coats), secrets.randbelow(2))
        roll -= weight


def remember(home, pets):
    known = {(p.kind, p.coat) for p in home.seen}
    for pet in pets:
        key = pet.kind, pet.coat
        if key not in known:
            home.seen.append(deepcopy(pet))
            known.add(key)


ALBUM_SIZE = 3 * sum(len(coats) for _, coats in TIERS)
ALBUM_TITLE = "Хранитель чистых лапок"


def complete_album(repo, user, home):
    if home.completed or len(home.seen) != ALBUM_SIZE:
        return False
    rewards = ListCollection(repo, "rewards")
    reward = rewards.find_by(name=ALBUM_TITLE, dynamic_key=None)
    if reward is None:
        reward = rewards.add(Reward(0, ALBUM_TITLE, "🐾", "Все 54 окраса в альбоме «Чистые лапки»"))
    if reward.id not in user.reward_ids:
        user.reward_ids.append(reward.id)
    home.completed = True
    return True


def today():
    return datetime.now(timezone(timedelta(hours=3))).date()


def guest(day):
    n = day.toordinal()
    name, story = GUESTS[n % len(GUESTS)]
    return Pet(name, n % 3, (n * 7 + n // 9) % 18, n // 3 % 2), story


def check(ok, message="Проверь данные питомца"):
    if not ok:
        raise web.HTTPBadRequest(text=message)


def index(data, key, count):
    value = data.get(key)
    check(type(value) is int and 0 <= value < count)
    return value


def decorate(home, data, user):
    category = data.get("category")
    check(isinstance(category, str) and category in PRICES)
    item = index(data, "item", len(PRICES[category]))
    target = home.pets[index(data, "slot", len(home.pets))] if category == "bow" else home
    key = f"{category}{item}"
    cost = PRICES[category][item]
    if cost and key not in home.owned:
        check(data.get("price") == cost, "Цена изменилась")
        check(user.monkeys >= cost, "Не хватает обезьянок")
        user.monkeys -= cost
        home.owned.append(key)
    setattr(target, category, item)


@dataclass
class Session:
    token: str
    start: float
    day: str
    pet: Pet
    daily: bool
    invited: bool
    rescue: bool


def finish(home, data, user, session, day):
    if not session or session.token != data.get("token") or session.day != day:
        raise web.HTTPConflict(text="Начни уход заново")
    check(monotonic() - session.start >= 3, "Ещё немного ухода")
    # Strokes are bounded client telemetry. The payout cap, date, pet and prices are server-owned.
    strokes = data.get("strokes")
    check(isinstance(strokes, list) and len(strokes) == 4 and
          all(type(count) is int and 0 <= count <= 10000 for count in strokes))
    sponge, foam, brush, affection = strokes
    check(sponge + foam >= 8 and brush >= 28, "Сначала закончи чистку")
    secret = affection >= 4
    reward = 0
    if session.daily:
        if home.paid != day:
            reward += 20
            home.paid = day
        if secret and home.bonus != day:
            reward += 5
            home.bonus = day
    if session.rescue:
        home.clean = True
    user.monkeys += reward
    home.album.insert(0, Visit(session.pet, day, secret, session.daily, home.room, home.rug, home.toy, session.invited))
    del home.album[40:]
    return reward


class Homes:
    def __init__(self):
        self.lock = asyncio.Lock()
        self.sessions = {}

    async def handle(self, request):
        uid = require_user(request)
        repo = request.app["repository"]
        try:
            data = await request.json() if request.method == "POST" else {}
        except ValueError:
            raise web.HTTPBadRequest(text="Некорректный запрос")
        check(isinstance(data, dict))
        async with self.lock:
            day = today()
            stamp = day.isoformat()
            visitor, story = guest(day)
            existing = next((u for u in repo.db.users if u.id == uid), None)
            user = existing or User(uid)
            home = deepcopy(repo.db.pet_homes.get(str(uid)) or PetHome())
            home.fed_until.extend([0] * (len(home.pets) - len(home.fed_until)))
            remember(home, home.pets + home.delivery + [v.pet for v in home.album])
            result = {}
            if request.method == "GET" and request.query.get("invite"):
                result["invitation"] = links.decode(request.query["invite"])
            if request.method == "POST":
                if home.revision != data.get("revision") or data.get("day") != stamp:
                    raise web.HTTPConflict(text="Домик обновился. Открой его заново")
                action = data.get("action")
                metrics = request.app.get("metrics")
                if action == "invite":
                    if "visit" in data:
                        visit = home.album[index(data, "visit", len(home.album))]
                        code = links.encode(visit.pet, visit, visit.secret)
                    else:
                        code = links.encode(home.pets[index(data, "slot", len(home.pets))], home)
                    if metrics:
                        metrics.inc("pets_actions_total", {"user_id": str(uid), "action": "card" if "visit" in data else "invite"})
                    return web.json_response({"code": code, "url": links.url(request.app.get("bot"), code)})
                previous = len(home.seen)
                if action == "begin":
                    daily = data.get("daily") is True
                    invited = data.get("invite")
                    rescue = data.get("rescue") is True
                    if rescue:
                        check(home.delivery and not home.clean and not daily and not invited)
                        pet = home.delivery[0]
                    elif invited:
                        check(isinstance(invited, str) and not daily)
                        pet = Pet(**links.decode(invited)["pet"])
                    else:
                        pet = visitor if daily else home.pets[index(data, "slot", len(home.pets))]
                    session = Session(secrets.token_urlsafe(24), monotonic(), stamp, pet, daily, bool(invited), rescue)
                    self.sessions[uid] = session
                    if metrics:
                        metrics.inc("pets_actions_total", {"user_id": str(uid), "action": "begin"})
                    return web.json_response({"token": session.token})
                if action == "finish":
                    result["reward"] = finish(home, data, user, self.sessions.get(uid), stamp)
                    remember(home, [home.album[0].pet])
                elif action == "claim":
                    check(len(home.seen) == ALBUM_SIZE and not home.completed)
                elif action == "meet":
                    code = data.get("invite")
                    check(code is None or isinstance(code, str))
                    if code is not None:
                        result["invitation"] = links.decode(code)
                        remember(home, [Pet(**result["invitation"]["pet"])])
                    else:
                        remember(home, [visitor])
                elif action == "open":
                    check(not home.delivery, "Питомец уже ждёт тебя")
                    home.delivery = [delivery()]
                    remember(home, home.delivery)
                elif action == "adopt" or (action == "release" and data.get("rescue") is True):
                    check(home.delivery and home.clean, "Сначала закончи чистку")
                    if action == "adopt":
                        check(len(home.pets) < 12, "Дома нет места")
                        home.pets.append(home.delivery[0])
                        home.fed_until.append(0)
                    home.delivery.clear()
                    home.clean = False
                elif action == "release":
                    slot = index(data, "slot", len(home.pets))
                    home.pets.pop(slot)
                    home.fed_until.pop(slot)
                    if home.favorite == slot:
                        home.favorite = 0
                    elif home.favorite > slot:
                        home.favorite -= 1
                elif action == "feed":
                    slot = index(data, "slot", len(home.pets))
                    now = int(time())
                    check(home.fed_until[slot] <= now, "Животик ещё полон")
                    home.fed_until[slot] = now + 3600
                elif action == "save":
                    slot = index(data, "slot", len(home.pets))
                    check(not {"kind", "coat", "ears", "bow"}.intersection(data))
                    name = data.get("name")
                    check(isinstance(name, str) and 1 <= len(name.strip()) <= 18 and name.isprintable())
                    home.pets[slot].name = name.strip()
                elif action == "favorite":
                    home.favorite = index(data, "slot", len(home.pets))
                elif action == "decorate":
                    decorate(home, data, user)
                else:
                    raise web.HTTPBadRequest(text="Неизвестное действие")
                if complete_album(repo, user, home):
                    result["achievement"] = ALBUM_TITLE
                self.sessions.pop(uid, None)
                home.revision += 1
                repo.db.pet_homes[str(uid)] = home
                if existing is None:
                    repo.db.users.append(user)
                await repo.save()
                if metrics:
                    event = "return" if action == "release" and data.get("rescue") is True else action
                    if event in {"open", "finish", "adopt", "return", "release", "feed", "decorate"}:
                        metrics.inc("pets_actions_total", {"user_id": str(uid), "action": event})
                    if action == "open":
                        pet = home.delivery[0]
                        tier = next(i for i, (_, coats) in enumerate(TIERS) if pet.coat in coats)
                        metrics.inc("pets_boxes_total", {"user_id": str(uid), "kind": str(pet.kind), "tier": str(tier)})
                    if len(home.seen) > previous:
                        metrics.inc("pets_album_total", {"user_id": str(uid), "event": "discovery"})
                    if "achievement" in result:
                        metrics.inc("pets_album_total", {"user_id": str(uid), "event": "complete"})
            return web.json_response({**asdict(home), **result, "balance": user.monkeys, "prices": PRICES,
                                      "tiers": [[w, len(c)] for w, c in TIERS],
                                      "day": stamp, "guest": asdict(visitor), "story": story},
                                     headers={"Cache-Control": "private, no-store"})


def photo(raw):
    try:
        with Image.open(io.BytesIO(raw), formats=["JPEG"]) as image:
            check(max(image.size) <= 1600)
            output = io.BytesIO()
            image.convert("RGB").save(output, "JPEG", quality=92)
            return output.getvalue()
    except (UnidentifiedImageError, OSError, Image.DecompressionBombError):
        raise web.HTTPBadRequest(text="Не удалось прочитать снимок")


async def share(request):
    uid = require_user(request)
    bot = request.app.get("bot")
    code = request.query.get("invite")
    card = links.decode(code) if code else None
    link = links.url(bot, code)
    if not link:
        raise web.HTTPServiceUnavailable(text="Telegram недоступен")
    raw = await request.read()
    check(len(raw) < 1_000_000)
    jpeg = await asyncio.to_thread(photo, raw)
    try:
        file_id = await upload_share_image(bot, uid, jpeg)
        result = InlineQueryResultCachedPhoto(
            id=secrets.token_urlsafe(16), photo_file_id=file_id, caption=links.caption(card),
            reply_markup=InlineKeyboardMarkup([[InlineKeyboardButton("Поиграть" if card else "В домик", url=link)]]))
        prepared = await prepare_share(bot, uid, result)
    except TelegramError:
        raise web.HTTPBadGateway(text="Не удалось подготовить фото для Telegram")
    return web.json_response({"id": prepared.id})


def register_routes(app):
    homes = Homes()
    app.router.add_get("/api/pets", homes.handle)
    app.router.add_post("/api/pets", homes.handle)
    app.router.add_post("/api/pets/share", share)
