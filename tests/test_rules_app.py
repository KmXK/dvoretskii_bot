from types import SimpleNamespace as NS
from unittest.mock import AsyncMock

import pytest
from aiohttp import FormData, web
from aiohttp.test_utils import TestClient, TestServer
from telegram import ReactionTypeEmoji

from steward.api.auth import SESSION_COOKIE, make_session_token
from steward.data.models.db import parse_from_dict, serialize_to_dict
from steward.data.models.rule import Response, Rule, RulePattern
from steward.data.models.user import User
from steward.features.rule import RuleFeature
from steward.features.rule_answer import RuleAnswerFeature
from steward.features.rule_media import capture_reply, drafts
from steward.features.rules_http import register_routes
from tests.conftest import make_context, make_repository, make_text_context


@pytest.fixture
async def api(monkeypatch):
    monkeypatch.setenv("TELEGRAM_BOT_TOKEN", "test-token")
    repo = make_repository()
    repo.db.users.append(User(42, "user", [-10, -20, -30]))
    for chat in (-10, -20):
        repo.chat_settings_for(chat).enabled_capabilities.add("rules")
    bot = NS(
        username="testbot",
        get_chat_member=AsyncMock(return_value=NS(status="member")),
        get_chat_administrators=AsyncMock(return_value=[]),
        send_message=AsyncMock(return_value=NS(message_id=7)),
        send_photo=AsyncMock(),
        copy_message=AsyncMock(),
    )
    app = web.Application()
    app["repository"], app["bot"] = repo, bot
    register_routes(app)
    async with TestClient(TestServer(app)) as client:
        client.session.cookie_jar.update_cookies({SESSION_COOKIE: make_session_token(42)})
        yield client, repo, bot
    drafts.clear()


PATH = "/api/rules/-10"
NEW = dict(
    action="save",
    key="Кофе?",
    mode="exact",
    sensitive=False,
    users=[0],
    answers=[dict(text="Да", weight=1000)],
)


async def first(client, path=PATH):
    return (await (await client.get(path)).json())["rules"][0]


async def answer(repo, bot, text="кофе?", chat=-10):
    feature = RuleAnswerFeature()
    feature.repository, feature.bot = repo, bot
    ctx = make_text_context(text, repo=repo, user_id=42, chat_id=chat)
    ctx.bot = bot
    return await feature.chat(ctx), ctx.message


async def test_command_opens_editor(monkeypatch):
    monkeypatch.setenv("WEB_APP_SHORT_NAME", "menu")
    repo = make_repository()
    ctx = make_context("rules", repo=repo, chat_id=-10)
    ctx.bot.username = "testbot"
    feature = RuleFeature()
    feature.repository, feature.bot = repo, ctx.bot
    assert await feature.chat(ctx)
    markup = ctx.message.reply_text.call_args.kwargs["reply_markup"]
    assert markup.inline_keyboard[0][0].url == "https://t.me/testbot/menu?startapp=rules_-10"


async def test_share_paused_edit_and_remove(api):
    client, repo, bot = api
    assert (await client.post(PATH, json=NEW)).status == 200
    assert not (await answer(repo, bot, "Кофе"))[0]
    assert (await answer(repo, bot))[0]
    original = await first(client)
    assert (await client.post(PATH, json=dict(original, action="toggle"))).status == 200
    assert not (await answer(repo, bot))[0]
    assert (await client.post(PATH, json=dict(original, action="save"))).status == 400
    paused = await first(client)
    payload = dict(action="share", rules=[paused], targets=[-20])
    assert (await client.post(PATH, json=payload)).status == 200
    repo.db = parse_from_dict(serialize_to_dict(repo.db))
    assert not (await answer(repo, bot))[0]
    assert (await answer(repo, bot, chat=-20))[0]
    shared = await first(client, "/api/rules/-20")
    assert shared["shared"] and shared["on"]
    assert (await client.post(PATH, json=dict(shared, action="save", key="Чай"))).status == 200
    assert (await answer(repo, bot, "чай", -20))[0]
    assert (await client.post(PATH, json=dict(await first(client), action="remove"))).status == 200
    assert repo.db.rules[0].chats == {-20}


async def test_reject_out_of_scope_and_untrusted_references(api):
    client, repo, bot = api
    for chat in [-30, -40, 55]:
        assert (await client.get(f"/api/rules/{chat}")).status == 403
    for update in (
        dict(users=[77]),
        dict(mode="regex", key="("),
        dict(answers=[dict(weight=1001, text="x")]),
        dict(answers=[dict(weight=1, file_id="fake", from_chat_id=-20, message_id=3)]),
    ):
        assert (await client.post(PATH, json=dict(NEW, **update))).status == 400
    assert not repo.db.rules
    await client.post(PATH, json=NEW)
    for targets in [[-30], [-20, -999]]:
        result = await client.post(
            PATH, json=dict(action="share", rules=[await first(client)], targets=targets)
        )
        assert result.status == 400
    assert repo.db.rules[0].chats == {-10}
    bot.get_chat_member.return_value = NS(status="left")
    assert (await client.get(PATH)).status == 403


async def test_legacy_copy_and_editor_access(api):
    client, repo, bot = api
    repo.db.rules.append(Rule({0}, RulePattern("Кофе"), [Response(-44, 8, 1000)], [], 7, {-10}))
    old = await first(client)
    assert "from_chat_id" not in old["answers"][0]
    assert (await client.post(PATH, json=dict(old, action="remove"))).status == 403
    repo.chat_settings_for(-10).chat_admins.add(42)
    assert (await client.post(PATH, json=dict(old, action="save"))).status == 200
    assert repo.db.rules[0].responses[0].from_chat_id == -44
    assert (await client.post(PATH, json=dict(await first(client), action="preview", index=0))).status == 200
    bot.copy_message.assert_awaited_once_with(42, -44, 8)


@pytest.mark.parametrize("kind", ["media", "reaction", "gallery"])
async def test_telegram_draft(api, kind):
    client, repo, bot = api
    key = (await (await client.post(PATH, json=dict(action="begin"))).json())["key"]
    path = PATH + "?draft=" + key
    assert (await client.get("/api/rules/-20?draft=" + key)).status == 410
    user = NS(id=42)
    message = NS(
        from_user=user,
        chat_id=42,
        message_id=8,
        photo=[NS(file_id="photo-id")],
        caption="кофе",
        reply_to_message=NS(message_id=7),
    )
    if kind == "gallery":
        bot.send_photo.return_value = message
        data = FormData()
        data.add_field("media", b"sample", filename="test.jpg", content_type="image/jpeg")
        item = await (await client.post(path, data=data)).json()
    else:
        assert (await client.post(path, json=dict(action="prompt", kind=kind, form=NEW))).status == 200
        update = NS(effective_chat=NS(id=42, type="private"), message=None, message_reaction=None)
        if kind == "reaction":
            update.message_reaction = NS(user=user, message_id=7, new_reaction=[ReactionTypeEmoji("🔥")])
        else:
            update.message = message
        user.id = 43
        assert not await capture_reply(update, bot)
        user.id = 42
        assert await capture_reply(update, bot)
        state = await (await client.get(path)).json()
        assert state["form"] == NEW
        item = state["received"][0]
    assert "file_id" not in item
    assert (await client.post(path, json=dict(NEW, answers=[dict(item, weight=1000)]))).status == 200
    assert key not in drafts
    ok, msg = await answer(repo, bot)
    assert ok
    if kind == "reaction":
        assert msg.set_reaction.await_args.args[0][0].emoji == "🔥"
    else:
        bot.send_photo.assert_awaited_with(-10, "photo-id", reply_to_message_id=1, caption="кофе")
        bot.get_file = AsyncMock(
            return_value=NS(file_size=3, download_as_bytearray=AsyncMock(return_value=b"img"))
        )
        preview = await client.post(PATH, json=dict(await first(client), action="media", index=0))
        assert preview.content_type == "image/jpeg" and await preview.read() == b"img"
        bot.get_file.assert_awaited_once_with("photo-id")


async def test_link_does_not_grant_source_edit_and_failed_save_rolls_back(api):
    client, repo, bot = api
    repo.db.rules.append(Rule({0}, RulePattern("hello"), [Response(0, 0, 1000, text="hi")], [], 7, {-10}))
    old = await first(client)
    payload = dict(action="share", rules=[old, old], targets=[42])
    assert (await client.post(PATH, json=payload)).status == 200
    own_path = "/api/rules/42"
    linked = await first(client, own_path)
    assert linked["local"] and not linked["editable"]
    assert (await client.post(own_path, json=dict(linked, action="save", key="changed"))).status == 403
    repo.save = AsyncMock(side_effect=RuntimeError("storage unavailable"))
    assert (await client.post(own_path, json=dict(linked, action="toggle"))).status == 500
    assert (await first(client, own_path))["on"]
