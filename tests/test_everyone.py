from unittest.mock import AsyncMock

import pytest
from telethon.tl.types import User

from steward.features.everyone import EveryoneFeature
from tests.conftest import make_context, make_text_context


async def _replies(text, participants):
    if text.startswith("/"):
        command, _, args = text[1:].partition(" ")
        ctx = make_context(command, args, user_id=1)
    else:
        ctx = make_text_context(text, user_id=1)
    ctx.client.get_participants = AsyncMock(return_value=participants)
    assert await EveryoneFeature().chat(ctx)
    return [call.kwargs["text"] for call in ctx.message.reply_text.await_args_list]


@pytest.mark.parametrize(("command", "suffix"), [
    ("/everyone@testbot Сбор в 18:00 <зал>", " Сбор в 18:00 &lt;зал&gt;"),
    ("@everyone", ""),
])
async def test_visible_tags_follow_text(command, suffix):
    participants = [
        User(1, username="sender"), User(2, username="some_bot", bot=True),
        User(3, username="user_one"), User(4, first_name="Аня & Саша"),
    ]
    assert await _replies(command, participants) == [
        '<a href="tg://user?id=3">allo</a><a href="tg://user?id=4">o</a>'
        + suffix + '\n(@user_one <a href="tg://user?id=4">Аня &amp; Саша</a>)'
    ]


async def test_long_list_keeps_every_tag_and_sends_command_text_once():
    participants = [User(i, username=f"user_{i}") for i in range(2, 33)]
    replies = await _replies("/everyone собрание", participants)
    assert sum(reply.count("собрание") for reply in replies) == 1
    tag_lists = [reply.split("\n")[1] for reply in replies]
    assert all(tags.startswith("(") and tags.endswith(")") for tags in tag_lists)
    assert [tag for tags in tag_lists for tag in tags[1:-1].split()] == [
        f"@{user.username}" for user in participants
    ]


async def test_long_literal_text_keeps_tags_intact():
    extra = "<" * 4080
    assert await _replies(f"/everyone {extra}", [User(2, username="user_two")]) == [
        '<a href="tg://user?id=2">allo</a>', extra, "(@user_two)",
    ]
