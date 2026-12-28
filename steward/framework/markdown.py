"""Prepare native rich messages and render simple replies as Telegram HTML.

Telegram's legacy `Markdown` parse_mode is fragile: any unescaped `_`, `*`, `[`
or backtick in the model's output blows up the whole message. HTML mode is
much more permissive — we only have to escape `<`, `>`, `&` and emit a small
set of tags.

This converter handles the patterns LLMs actually produce:
- ```fenced``` code blocks (with optional language tag)
- `inline` code
- **bold** / __bold__
- *italic* / _italic_
- [text](url) links
- ~~strikethrough~~
"""
from __future__ import annotations

import html
import re

_FENCED_CODE_RE = re.compile(r"```([a-zA-Z0-9_+-]*)\n?(.*?)```", re.DOTALL)
_INLINE_CODE_RE = re.compile(r"`([^`\n]+)`")
_BOLD_STAR_RE = re.compile(r"\*\*([^*\n]+?)\*\*")
_BOLD_UNDER_RE = re.compile(r"(?<![a-zA-Z0-9_])__([^_\n]+?)__(?![a-zA-Z0-9_])")
_ITALIC_STAR_RE = re.compile(r"(?<![a-zA-Z0-9*])\*([^*\n]+?)\*(?![a-zA-Z0-9])")
_ITALIC_UNDER_RE = re.compile(r"(?<![a-zA-Z0-9_])_([^_\n]+?)_(?![a-zA-Z0-9_])")
_STRIKE_RE = re.compile(r"~~([^~\n]+?)~~")
_CITATION_RE = re.compile(r"\[\[([^\]\n]+?)\]\]\(([^)\s]+?)\)")
_LINK_RE = re.compile(r"\[([^\]\n]+?)\]\(([^)\s]+?)\)")
_BLOCK = re.compile(
    r"^ {0,3}(?:\\?(?:#{1,6}|[-+*]|>|\d+\\?[.)])[ \t]+|\\?\|.*\||:?-+\s*\||```|~~~)",
    re.MULTILINE,
)
_ESCAPED_MARKER = re.compile(r"^( {0,3}\d*)\\(?=(?:#{1,6}|[-+*>.)])[ \t]+|\|.*\|)")
_RICH_ESCAPES = {"<": "&lt;", "![": r"\!["}


def rich_markdown(text: str, *, force: bool = False) -> str | None:
    """Keep simple replies as regular messages. Use native Markdown for blocks and long answers."""
    if not force and not _BLOCK.search(text):
        return None

    lines = []
    fence = None
    for line in text.split("\n"):
        if marker := re.match(r"^ {0,3}(```+|~~~+)", line):
            if fence is None:
                fence = marker[1]
            elif marker[1].startswith(fence) and not line[marker.end():].strip():
                fence = None
        elif not fence:
            line = _ESCAPED_MARKER.sub(r"\1", line)
            # Copied Markdown can have an empty paragraph between every pair of table rows.
            if (line.lstrip().startswith("|") and len(lines) >= 2
                    and not lines[-1].strip() and lines[-2].lstrip().startswith("|")):
                lines.pop()
            # Rich Markdown accepts HTML, including bot buttons, and remote media embeds.
            line = re.sub(r"`[^`]+`|<|!\[", lambda m: _RICH_ESCAPES.get(m[0], m[0]), line)
        lines.append(line)
    return "\n".join(lines)


def md_to_html(text: str) -> str:
    """Convert Markdown text to Telegram HTML. Safe to call on plain text."""
    if not text:
        return text

    text = text.replace("\x00", "\ufffd")
    placeholders: list[str] = []

    def _stash(content: str) -> str:
        placeholders.append(content)
        return f"\x00{len(placeholders) - 1}\x00"

    def _stash_fenced(match: re.Match[str]) -> str:
        return _stash(f"<pre>{html.escape(match.group(2))}</pre>")

    def _stash_inline(match: re.Match[str]) -> str:
        return _stash(f"<code>{html.escape(match.group(1))}</code>")

    text = _FENCED_CODE_RE.sub(_stash_fenced, text)
    text = _INLINE_CODE_RE.sub(_stash_inline, text)

    def _link(match: re.Match[str], citation: bool = False) -> str:
        label = f"[{match[1]}]" if citation else match[1]
        opening = _stash(f'<a href="{html.escape(match[2], quote=True)}">')
        return opening + label + _stash("</a>")

    text = _CITATION_RE.sub(lambda match: _link(match, citation=True), text)
    text = _LINK_RE.sub(_link, text)
    text = html.escape(text, quote=False)

    text = _BOLD_STAR_RE.sub(r"<b>\1</b>", text)
    text = _BOLD_UNDER_RE.sub(r"<b>\1</b>", text)
    text = _ITALIC_STAR_RE.sub(r"<i>\1</i>", text)
    text = _ITALIC_UNDER_RE.sub(r"<i>\1</i>", text)
    text = _STRIKE_RE.sub(r"<s>\1</s>", text)
    def _restore(match: re.Match[str]) -> str:
        idx = int(match.group(1))
        return placeholders[idx]

    text = re.sub(r"\x00(\d+)\x00", _restore, text)
    return text
