"""Compose Telegram HTML from literal text, preserving escaping at fragment boundaries."""
from html import escape

from telegram.helpers import mention_html

from steward.framework.markdown import md_to_html


class Html(str):
    """Rendered Telegram markup. Construct fragments with the functions below."""


def markdown(value: str) -> Html:
    """Render the supported Markdown subset used in model responses."""
    return Html(md_to_html(value))


def literal(value: str) -> Html:
    return Html(escape(value))


def join(*parts: str, sep: str = "") -> Html:
    return Html(literal(sep).join(part if isinstance(part, Html) else literal(part) for part in parts))


def bold(value: str) -> Html:
    return Html(f"<b>{join(value)}</b>")


def italic(value: str) -> Html:
    return Html(f"<i>{join(value)}</i>")


def code(value: str) -> Html:
    return Html(f"<code>{literal(value)}</code>")


def pre(value: str) -> Html:
    return Html(f"<pre>{literal(value)}</pre>")


def link(label: str, url: str) -> Html:
    return Html(f'<a href="{escape(url, quote=True)}">{join(label)}</a>')


def mention(user_id: int, name: str) -> Html:
    return Html(mention_html(user_id, name))


def spoiler(text: str) -> Html:
    return Html(f"<tg-spoiler>{join(text)}</tg-spoiler>")


def expandable(text: str, header: str = "") -> Html:
    contents = join(bold(header), "\n", text) if header else join(text)
    return Html(f"<blockquote expandable>{contents}</blockquote>")


def parse_mode(value: str | None, *, html: bool, markdown: bool) -> str | None:
    if isinstance(value, Html) or html:
        return "HTML"
    return "Markdown" if markdown else None


async def send_text(bot, chat_id: int, text: str, *, html: bool = False, markdown: bool = False, **options):
    return await bot.send_message(
        chat_id=chat_id, text=text, parse_mode=parse_mode(text, html=html, markdown=markdown), **options,
    )
