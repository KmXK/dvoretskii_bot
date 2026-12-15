"""Private pet homes. Only a completed daily visit can change the balance in a player's favour."""
import asyncio
import io
import secrets
from copy import deepcopy
from dataclasses import asdict, dataclass
from datetime import datetime, timedelta, timezone
from time import monotonic

from aiohttp import web
from PIL import Image, UnidentifiedImageError
from telegram import InlineQueryResultCachedPhoto, InlineKeyboardButton, InlineKeyboardMarkup
from telegram.error import TelegramError

from steward.api.auth import require_user
from steward.data.models.pets import Pet, PetHome, Visit
from steward.data.models.user import User
from steward.framework.share import prepare_share, upload_share_image
from . import links

PRICES = {"room": [0, 0, 30], "rug": [0, 0, 0, 15, 20, 25], "toy": [0, 0, 10, 15], "bow": [0, 0, 10, 15, 20]}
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
    invited: bool = False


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
            result = {}
            if request.method == "GET" and request.query.get("invite"):
                result["invitation"] = links.decode(request.query["invite"])
            if request.method == "POST":
                if home.revision != data.get("revision") or data.get("day") != stamp:
                    raise web.HTTPConflict(text="Домик обновился. Открой его заново")
                action = data.get("action")
                if action == "invite":
                    if "visit" in data:
                        visit = home.album[index(data, "visit", len(home.album))]
                        code = links.encode(visit.pet, visit, visit.secret)
                    else:
                        code = links.encode(home.pets[index(data, "slot", len(home.pets))], home)
                    return web.json_response({"code": code, "url": links.url(request.app.get("bot"), code)})
                if action == "begin":
                    daily = data.get("daily") is True
                    invited = data.get("invite")
                    if invited:
                        check(isinstance(invited, str) and not daily)
                        pet = Pet(**links.decode(invited)["pet"])
                    else:
                        pet = visitor if daily else home.pets[index(data, "slot", len(home.pets))]
                    session = Session(secrets.token_urlsafe(24), monotonic(), stamp, pet, daily, bool(invited))
                    self.sessions[uid] = session
                    return web.json_response({"token": session.token})
                if action == "finish":
                    result["reward"] = finish(home, data, user, self.sessions.get(uid), stamp)
                    del self.sessions[uid]
                elif action == "save":
                    slot = index(data, "slot", min(len(home.pets) + 1, 12))
                    name = data.get("name")
                    check(isinstance(name, str) and 1 <= len(name.strip()) <= 18 and name.isprintable())
                    pet = Pet(name.strip(), index(data, "kind", 3), index(data, "coat", 18), index(data, "ears", 2))
                    if slot == len(home.pets):
                        home.pets.append(pet)
                    else:
                        pet.bow = home.pets[slot].bow
                        home.pets[slot] = pet
                elif action == "favorite":
                    home.favorite = index(data, "slot", len(home.pets))
                elif action == "decorate":
                    decorate(home, data, user)
                else:
                    raise web.HTTPBadRequest(text="Неизвестное действие")
                home.revision += 1
                repo.db.pet_homes[str(uid)] = home
                if existing is None:
                    repo.db.users.append(user)
                await repo.save()
            return web.json_response({**asdict(home), **result, "balance": user.monkeys, "prices": PRICES,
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
