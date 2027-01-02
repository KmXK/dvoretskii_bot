"""Contract for every slash command, independent of a specific feature."""
from types import SimpleNamespace

import pytest

from steward.framework import CommandInput, Feature, FeatureContext, subcommand
from tests.conftest import DEFAULT_USER_ID, make_context


_PHOTO = {"photo": [{"file_id": "image", "file_unique_id": "photo", "width": 50, "height": 30}]}
_DOCUMENT = {"document": {"file_id": "doc", "file_unique_id": "pdf", "mime_type": "application/pdf"}}


class _Save(Feature):
    command = "save"
    aliases = ("keep",)
    received = None

    @subcommand("<id:int>", comment=True)
    async def save(self, ctx: FeatureContext, content: CommandInput, id: int):
        self.received = id, content

    @subcommand("clear", admin=True)
    async def clear(self, ctx: FeatureContext, _content: CommandInput):
        self.received = "cleared"


def test_registration_requires_explicit_command_input():
    async def old(self, ctx):
        pass

    async def missing(self, ctx, id: int):
        pass

    async def optional(self, ctx, content: CommandInput = None):
        pass

    for func in (old, missing, optional):
        with pytest.raises(TypeError, match="CommandInput"):
            subcommand()(func)

    with pytest.raises(ValueError, match="parsed argument"):
        subcommand("<content:str>")(_Save.save)
    with pytest.raises(ValueError, match=":rest"):
        subcommand("<text:rest>", comment=True)(_Save.save)


@pytest.mark.parametrize("current,reply,ids", [
    (None, None, []),
    (_PHOTO, None, [10]),
    (None, _DOCUMENT, [9]),
    (_PHOTO, _DOCUMENT, [9, 10]),
])
async def test_same_handler_with_or_without_attachments(telegram_command, current, reply, ids):
    ctx, _ = telegram_command("keep", current=current, reply=reply, args="7")
    feature = _Save()
    assert await feature.chat(ctx)
    number, content = feature.received
    assert number == 7
    assert content.current.text == ""
    assert content.empty == (not ids)
    assert [part.message_id for part in content.parts] == ids
    assert [a.message_id for a in content.attachments] == ids
    assert content.first_image() is (ctx.message if current else None)
    ctx.client.get_messages.assert_not_awaited()


async def test_reply_is_data_and_comment_keeps_formatting(telegram_command):
    comment = "моя  подпись\nвторая строка"
    original = "/clear 100"
    ctx, _ = telegram_command(
        "save", args=f"5 {comment}", current=_PHOTO,
        reply={**_DOCUMENT, "caption": original, "has_protected_content": True},
    )
    feature = _Save()
    assert await feature.chat(ctx)
    number, content = feature.received
    assert number == 5
    assert content.sources == (content.current, content.reply)
    assert [part.full_text for part in content.parts] == [original, comment]
    assert [a.caption for a in content.attachments] == [original, comment]
    assert [a.source for a in content.attachments] == [ctx.message.reply_to_message, ctx.message]
    assert content.reply.protected and content.reply.author.id == 7
    assert content.current.author.id == DEFAULT_USER_ID


async def test_other_chat_is_never_used_as_input(telegram_command):
    ctx, _ = telegram_command("save", args="1", reply={**_PHOTO, "chat": {"id": -99, "type": "group"}})
    feature = _Save()
    assert await feature.chat(ctx)
    assert feature.received[1].reply is None
    assert feature.received[1].empty


@pytest.mark.parametrize("reason", ["other_bot", "forward", "quote", "mid_caption"])
async def test_unaddressed_caption_cannot_trigger_admin_action(reason):
    ctx = make_context("save")
    ctx.repository.db.admin_ids = {DEFAULT_USER_ID}
    msg = ctx.message
    msg.text, msg.caption = None, "/save clear"
    if reason == "other_bot":
        msg.caption = "/save@anotherbot clear"
    elif reason == "forward":
        msg.forward_origin = object()
    elif reason == "quote":
        msg.caption_entities = [SimpleNamespace(offset=0, type="blockquote")]
    else:
        msg.caption = "try /save clear"
    feature = _Save()
    assert not await feature.chat(ctx)
    assert feature.received is None


async def test_permission_check_precedes_album_lookup(telegram_command):
    ctx, request = telegram_command("save", args="clear", current={**_PHOTO, "media_group_id": "5"})
    feature = _Save()
    assert await feature.chat(ctx)
    assert feature.received is None
    ctx.client.get_messages.assert_not_awaited()
    assert "Недостаточно прав" in request.calls[-1][1]["text"]


@pytest.mark.parametrize("sibling", ["/keep 4 next", "/save 5 next", "/delete", "/save@other 4 next"])
async def test_album_can_only_invoke_one_operation(telegram_command, sibling):
    ctx, request = telegram_command("save", args="4 first", current={**_PHOTO, "media_group_id": "5"})
    ctx.client.get_messages.return_value = [
        SimpleNamespace(id=11, grouped_id=5, raw_text=sibling),
        SimpleNamespace(id=10, grouped_id=5, raw_text="/save 4 first"),
    ]
    feature = _Save()
    assert await feature.chat(ctx)
    if sibling == "/keep 4 next":
        assert feature.received[1].current.full_text == "first\nnext"
        assert feature.received[1].current.message_ids == [10, 11]
    else:
        assert feature.received is None
        assert "разные команды" in request.calls[-1][1]["text"]
