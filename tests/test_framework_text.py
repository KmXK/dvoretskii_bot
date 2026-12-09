from unittest.mock import AsyncMock, MagicMock

from steward.framework import FeatureContext, text
from steward.helpers.md_to_html import md_to_html
from tests.conftest import make_context


async def test_fragments_escape_at_the_boundary_for_reply_edit_and_send():
    ctx = FeatureContext(**vars(make_context("example")))
    ctx.callback_query = MagicMock()
    ctx.callback_query.edit_message_text = AsyncMock()
    ctx.bot.send_message = AsyncMock()
    message = text.join(text.bold("A&B"), " ", text.mention(12, "<Alice>"), " ", text.spoiler("X<Y"))
    expected = '<b>A&amp;B</b> <a href="tg://user?id=12">&lt;Alice&gt;</a> <tg-spoiler>X&lt;Y</tg-spoiler>'
    for fn, args, target in [
        (ctx.reply, (message,), ctx.message.reply_text),
        (ctx.edit, (message,), ctx.callback_query.edit_message_text),
        (ctx.send_to, (1, message), ctx.bot.send_message),
    ]:
        await fn(*args)
        assert target.await_args.kwargs["text"] == expected
        assert target.await_args.kwargs["parse_mode"] == "HTML"
    await ctx.reply("plain <3", markdown=False)
    assert ctx.message.reply_text.await_args.kwargs["parse_mode"] is None
    await ctx.reply("*legacy*")
    assert ctx.message.reply_text.await_args.kwargs["parse_mode"] == "Markdown"


def test_links_escape_query_and_label_once():
    url = 'https://example.org/a_b_c?q=A&B="yes"'
    expected = '<a href="https://example.org/a_b_c?q=A&amp;B=&quot;yes&quot;">A&amp;B</a>'
    assert text.link("A&B", url) == expected
    assert md_to_html(f"[A&B]({url})") == expected
    assert text.expandable("x < 3", "A&B") == "<blockquote expandable><b>A&amp;B</b>\nx &lt; 3</blockquote>"
