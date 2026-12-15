from datetime import date, timedelta
from unittest.mock import Mock

import pytest
from aiohttp import web
from aiohttp.test_utils import TestClient, TestServer

from steward.api.auth import SESSION_COOKIE, make_session_token
from steward.data.models.db import parse_from_dict, serialize_to_dict
from steward.data.models.pets import Pet, PetHome
from steward.features.pets import http
from tests.conftest import make_repository


@pytest.fixture
async def client(monkeypatch):
    monkeypatch.setenv("TELEGRAM_BOT_TOKEN", "test-bot")
    app = web.Application()
    app["repository"] = make_repository()
    app["repository"].db.pet_homes["1"] = PetHome(pets=[Pet()])
    app["metrics"] = Mock()
    http.register_routes(app)
    async with TestClient(TestServer(app)) as c:
        yield c


def auth(uid):
    return {SESSION_COOKIE: make_session_token(uid)}


async def state(client, uid=1):
    return await (await client.get("/api/pets", cookies=auth(uid))).json()


async def act(client, action, status=200, uid=1, **fields):
    home = await state(client, uid)
    body = {"day": home["day"], "revision": home["revision"], "action": action, "slot": 0, **fields}
    response = await client.post("/api/pets", cookies=auth(uid), json=body)
    assert response.status == status, await response.text()
    if status == 200:
        return await response.json()


async def test_private_house_and_wardrobe(client):
    assert (await client.get("/api/pets")).status == 401
    assert (await client.post("/api/pets", json={})).status == 401
    client.server.app["repository"].db.pet_homes["1"].pets.append(Pet(kind=2, coat=17))
    await act(client, "save", name="Котя", slot=1)
    await act(client, "save", status=409, revision=0)
    await act(client, "favorite", slot=1)
    await act(client, "decorate", slot=1, category="bow", item=2, price=0, status=400)
    await act(client, "decorate", slot=1, category="bow", item=2, price=10)
    await act(client, "decorate", slot=0, category="bow", item=2, price=0)
    h = await act(client, "decorate", category="rug", item=5, price=25)
    assert h["balance"] == 65 and h["owned"] == ["bow2", "rug5"]
    assert h["favorite"] == 1 and h["pets"][1]["bow"] == 2 and h["rug"] == 5
    other = await state(client, 2)
    assert not other["pets"] and other["balance"] == 100
    assert other["guest"] == h["guest"]
    db = parse_from_dict(serialize_to_dict(client.server.app["repository"].db))
    assert db.pet_homes["1"].pets[1] == Pet("Котя", 2, 17, 0, 2)
    assert parse_from_dict({}).pet_homes == {}


async def test_bounded_input(client):
    for changes in ({"coat": -1}, {"coat": 18}, {"kind": True}, {"slot": 12}, {"name": "a\nb"}, {"name": ""}):
        body = {"name": "A", **changes}
        await act(client, "save", status=400, **body)
    await act(client, "decorate", category=[], item=0, status=400)
    await act(client, "favorite", slot=-1, status=400)
    await act(client, "save", name="A")
    client.server.app["repository"].db.users[0].monkeys = 5
    await act(client, "decorate", category="toy", item=3, price=15, status=400)
    assert (await state(client))["balance"] == 5


async def test_daily_reward_free_play_and_replays(client, monkeypatch):
    tick = 0
    monkeypatch.setattr(http, "monotonic", lambda: tick)
    monkeypatch.setattr(http, "today", lambda: date(2026, 12, 15))
    for daily, secret, reward in [(False, 4, 0), (True, 0, 20), (True, 4, 5), (True, 4, 0)]:
        session = await act(client, "begin", daily=daily)
        result = {**session, "strokes": [8, 8, 28, secret]}
        await act(client, "finish", status=400, **result)
        tick += 4
        await act(client, "finish", status=400, **session, strokes=[0, 0, 0, 0])
        await act(client, "finish", status=409, uid=2, **result)
        updated = await act(client, "finish", **result)
        assert updated["reward"] == reward and updated["album"][0]["daily"] == daily
        await act(client, "finish", status=409, **result)
    assert updated["balance"] == 125
    db = parse_from_dict(serialize_to_dict(client.server.app["repository"].db))
    assert len(db.pet_homes["1"].album) == 4
    stale = await act(client, "begin", daily=True)
    monkeypatch.setattr(http, "today", lambda: date(2026, 12, 16))
    await act(client, "finish", status=409, **stale, strokes=[10, 8, 28, 4])
    fresh = await act(client, "begin", daily=True)
    tick += 5
    assert (await act(client, "finish", **fresh, strokes=[10, 8, 28, 4]))["balance"] == 150


async def test_every_daily_story_and_reward(client, monkeypatch):
    day = date(2026, 12, 15)
    tick = 0
    monkeypatch.setattr(http, "today", lambda: day)
    monkeypatch.setattr(http, "monotonic", lambda: tick)
    stories = set()
    for _ in http.GUESTS:
        h = await state(client, 2)
        guest = h["guest"]
        stories.add((guest["name"], h["story"]))
        session = await act(client, "begin", uid=2, daily=True)
        tick += 4
        result = await act(client, "finish", uid=2, **session, strokes=[8, 8, 28, 4])
        assert result["reward"] == 25
        assert result["album"][0]["pet"] == guest
        assert not result["pets"] and not result["delivery"]
        day += timedelta(days=1)
    assert stories == set(http.GUESTS)


async def test_album_keeps_original_pet_and_decor(client, monkeypatch):
    await act(client, "decorate", category="room", item=2, price=30)
    await act(client, "decorate", category="rug", item=1)
    await act(client, "decorate", category="toy", item=3, price=15)
    monkeypatch.setattr(http, "monotonic", lambda: 10)
    session = await act(client, "begin")
    monkeypatch.setattr(http, "monotonic", lambda: 20)
    await act(client, "finish", **session, strokes=[24, 12, 70, 5])
    await act(client, "decorate", category="room", item=0)
    await act(client, "save", name="Новое имя")
    home = await state(client)
    visit = home["album"][0]
    assert visit["pet"]["name"] == "Булочка" and visit["secret"]
    assert (visit["room"], visit["rug"], visit["toy"]) == (2, 1, 3)
    assert home["balance"] == 55 and home["room"] == 0


def test_share_only_accepts_bounded_jpeg():
    import io
    from PIL import Image

    jpeg = io.BytesIO()
    Image.new("RGB", (640, 960)).save(jpeg, "JPEG")
    assert Image.open(io.BytesIO(http.photo(jpeg.getvalue()))).size == (640, 960)
    with pytest.raises(web.HTTPBadRequest):
        http.photo(b"not an image")
    jpeg = io.BytesIO()
    Image.new("RGB", (1601, 2)).save(jpeg, "JPEG")
    with pytest.raises(web.HTTPBadRequest):
        http.photo(jpeg.getvalue())


async def test_invite_snapshot_and_shared_result(client, monkeypatch):
    from steward.features.pets import links

    monkeypatch.setattr(http, "monotonic", lambda: 10)
    client.server.app["repository"].db.pet_homes["1"].pets = [Pet("Луна", 2, 17)]
    invite = await act(client, "invite")
    code = invite["code"]
    assert len(code) < 490 and links.decode(code)["secret"] is None
    await act(client, "save", name="Слива")
    response = await client.get("/api/pets?invite=" + code, cookies=auth(2))
    home = await response.json()
    card = home["invitation"]
    assert set(card) == {"pet", "secret", "rug", "toy", "room"}
    assert card["pet"]["name"] == "Луна" and card["pet"]["coat"] == 17
    assert not home["pets"]
    await act(client, "begin", uid=2, daily=True, invite=code, status=400)
    await act(client, "begin", uid=2, invite=code[:-4] + "abc", status=400)
    await act(client, "invite", uid=2, visit=0, status=400)
    session = await act(client, "begin", uid=2, invite=code)
    monkeypatch.setattr(http, "monotonic", lambda: 17)
    result = await act(client, "finish", uid=2, **session, strokes=[8, 8, 70, 5])
    assert result["reward"] == 0 and result["album"][0]["invited"]
    assert result["album"][0]["pet"] == card["pet"]
    assert (await state(client))["album"] == []
    shared = await act(client, "invite", uid=2, visit=0)
    final = links.decode(shared["code"])
    assert final["secret"] is True and "до и после" in links.caption(final)
    assert final["pet"]["name"] == "Луна"


async def test_telegram_card_has_playable_link(monkeypatch):
    import io
    from types import SimpleNamespace
    from unittest.mock import AsyncMock

    from PIL import Image
    from steward.features.pets import links

    monkeypatch.setenv("TELEGRAM_BOT_TOKEN", "test-bot")
    bot = SimpleNamespace(username="pets_test_bot")
    app = web.Application()
    app["repository"] = make_repository()
    app["repository"].db.pet_homes["1"] = PetHome(pets=[Pet()])
    app["bot"] = bot
    http.register_routes(app)
    mock_upload = AsyncMock(return_value="file")
    mock_prepare = AsyncMock(return_value=SimpleNamespace(id="prepared"))
    monkeypatch.setattr(http, "upload_share_image", mock_upload)
    monkeypatch.setattr(http, "prepare_share", mock_prepare)
    stream = io.BytesIO()
    Image.new("RGB", (300, 500)).save(stream, "JPEG")
    async with TestClient(TestServer(app)) as c:
        snapshot = await act(c, "invite")
        code = snapshot["code"]
        assert snapshot["url"].endswith("?startapp=pets_" + code)
        assert links.decode(code)["pet"]["name"] == "Булочка"
        response = await c.post("/api/pets/share?invite=" + code, cookies=auth(1), data=stream.getvalue())
        assert (await response.json())["id"] == "prepared"
        assert mock_upload.await_args.args[1] == 1
        result = mock_prepare.await_args.args[2]
        assert result.reply_markup.inline_keyboard[0][0].url == snapshot["url"]
        assert "Булочка" in result.caption
        assert result.reply_markup.inline_keyboard[0][0].text == "Поиграть"

        response = await c.post("/api/pets/share", cookies=auth(1), data=stream.getvalue())
        assert (await response.json())["id"] == "prepared"
        button = mock_prepare.await_args.args[2].reply_markup.inline_keyboard[0][0]
        assert button.text == "В домик" and button.url.endswith("?startapp=pets")


@pytest.mark.parametrize("keep", [True, False])
async def test_delivery(client, monkeypatch, keep):
    monkeypatch.setattr(http, "monotonic", lambda: 10)
    monkeypatch.setattr(http, "delivery", lambda: Pet(kind=1, coat=9))
    await act(client, "save", name="Обход", slot=1, status=400)
    h = await act(client, "open")
    pet, = h["delivery"]
    assert pet not in h["seen"]
    assert pet not in (await state(client))["seen"]
    await act(client, "open", status=400)
    await act(client, "adopt", status=400)
    await act(client, "release", rescue=True, status=400)
    s = await act(client, "begin", rescue=True)
    monkeypatch.setattr(http, "monotonic", lambda: 20)
    for strokes in ([16, 0, 28, 4], [0, 16, 28, 4], [8, 8, 27, 4]):
        await act(client, "finish", **s, strokes=strokes, status=400)
    assert pet not in (await state(client))["seen"]
    h = await act(client, "finish", **s, strokes=[12, 8, 40, 0])
    assert h["seen"][-1] == pet
    assert h["clean"] and h["album"][0]["pet"] == pet and not h["reward"]
    repo = client.server.app["repository"]
    assert parse_from_dict(serialize_to_dict(repo.db)).pet_homes["1"].delivery == [Pet(**pet)]
    if keep:
        assert (await act(client, "adopt"))["pets"][1] == pet
        await act(client, "favorite", slot=1)
        await act(client, "feed", slot=1)
        await act(client, "feed", slot=1, status=400)
        h = await act(client, "release")
        assert h["favorite"] == 0 and h["fed_until"][0] > 0
    else:
        await act(client, "release", rescue=True)
    h = await act(client, "release")
    assert not h["delivery"] and not h["pets"] and h["seen"] and h["album"][0]["pet"] == pet
    assert (await act(client, "open"))["delivery"]


def test_tier_distribution(monkeypatch):
    monkeypatch.setattr(http.secrets, "choice", lambda seq: seq[0])
    for roll, coat in [(0, 0), (59, 0), (60, 9), (86, 13), (97, 16), (99, 16)]:
        monkeypatch.setattr(http.secrets, "randbelow", lambda n: roll if n == 100 else 0)
        assert http.delivery().coat == coat


async def test_guest_discoveries_and_full_house(client, monkeypatch):
    code = (await act(client, "invite"))["code"]
    tick = 0
    monkeypatch.setattr(http, "monotonic", lambda: tick)
    for fields in ({"invite": code}, {"daily": True}):
        session = await act(client, "begin", uid=2, **fields)
        if not tick:
            assert not (await state(client, 2))["seen"]
        tick += 4
        h = await act(client, "finish", uid=2, **session, strokes=[8, 8, 28, 0])
        assert h["album"][0]["pet"] in h["seen"]
    assert h["album"][0]["pet"] == h["guest"] and h["balance"] == 120
    home = PetHome(pets=[Pet() for _ in range(12)], delivery=[Pet(kind=2)], clean=True)
    client.server.app["repository"].db.pet_homes["1"] = home
    await act(client, "adopt", status=400)
    await act(client, "release", slot=4)
    h = await act(client, "adopt")
    assert len(h["pets"]) == 12 and h["pets"][-1]["kind"] == 2 and not h["delivery"]


async def test_album_reward_and_metrics(client, monkeypatch):
    app = client.server.app
    metrics = app["metrics"]
    almost = [Pet(kind=k, coat=c) for k in range(3) for c in range(18)][:-1]
    repo = app["repository"]
    repo.db.pet_homes["1"] = PetHome(pets=[Pet()], seen=almost)
    monkeypatch.setattr(http, "delivery", lambda: Pet(kind=2, coat=17))
    h = await act(client, "open")
    assert not h["completed"] and "achievement" not in h
    monkeypatch.setattr(http, "monotonic", lambda: 10)
    session = await act(client, "begin", rescue=True)
    monkeypatch.setattr(http, "monotonic", lambda: 14)
    h = await act(client, "finish", **session, strokes=[8, 8, 28, 0])
    assert h["completed"] and h["achievement"] == http.ALBUM_TITLE
    reward = next(r for r in repo.db.rewards if r.name == http.ALBUM_TITLE)
    assert repo.db.users[0].reward_ids.count(reward.id) == 1
    await act(client, "open", status=400)
    await act(client, "claim", status=400)
    assert "achievement" not in await act(client, "feed")
    assert [c.args for c in metrics.inc.call_args_list] == [
        ("pets_actions_total", {"user_id": "1", "action": "open"}),
        ("pets_boxes_total", {"user_id": "1", "kind": "2", "tier": "3"}),
        ("pets_actions_total", {"user_id": "1", "action": "begin"}),
        ("pets_actions_total", {"user_id": "1", "action": "finish"}),
        ("pets_album_total", {"user_id": "1", "event": "discovery"}),
        ("pets_album_total", {"user_id": "1", "event": "complete"}),
        ("pets_actions_total", {"user_id": "1", "action": "feed"}),
    ]
    repo.db.pet_homes["2"] = PetHome(seen=almost + [Pet(kind=2, coat=17)])
    await act(client, "claim", uid=2)
    assert repo.db.users[1].reward_ids == [reward.id]
    assert sum(r.name == http.ALBUM_TITLE for r in repo.db.rewards) == 1


async def test_tool_shop(client):
    repo = client.server.app["repository"]
    tools = {"foam": 1, "sponge": 2, "brush": 3}
    for category, item in tools.items():
        fields = {"category": category, "item": item}
        await act(client, "decorate", **fields, price=0, status=400)
        await act(client, "decorate", **fields, price=item * 10)
        await act(client, "decorate", category=category, item=0)
        await act(client, "decorate", **fields, price=0)
    saved = parse_from_dict(serialize_to_dict(repo.db)).pet_homes["1"]
    assert saved.owned == ["foam1", "sponge2", "brush3"]
    assert (saved.foam, saved.sponge, saved.brush) == (1, 2, 3)
    assert (await state(client))["balance"] == 40
    assert (await state(client, 2))["brush"] == 0
    repo.db.users[0].monkeys = 5
    await act(client, "decorate", category="brush", item=1, price=10, status=400)
    assert (await state(client))["brush"] == 3 and repo.db.users[0].monkeys == 5
