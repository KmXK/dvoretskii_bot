from html import escape
from io import BytesIO
from threading import Lock

import pypdfium2
from PIL import ImageChops
from telegram import Message
from weasyprint import HTML
from weasyprint.urls import URLFetcherResponse


_PDFIUM_LOCK = Lock()

_STYLE = """
@page { size: 720px 1040px; margin: 20px; }
body { margin: 0; font: 21px/1.45 'DejaVu Sans', sans-serif; color: #182a36;
       overflow-wrap: anywhere; }
header { font-weight: bold; color: #1576a0; border-bottom: 2px solid #d3e5ec;
         padding-bottom: 6px; margin-bottom: 12px; }
p, blockquote, pre, h2, h3 { margin: 8px 0; white-space: pre-wrap; }
h2 { font-size: 1.35em; } h3 { font-size: 1.12em; }
small, figcaption { color: #4f6876; }
blockquote, .item { padding-left: 14px; border-left: 3px solid #77b6d2; }
pre, th { background: #e9f2f6; } pre { padding: 10px; }
table { width: 100%; border-collapse: collapse; table-layout: fixed; }
td, th { padding: 5px 8px; border: 1px solid #b7ccd5; white-space: pre-wrap; }
th, caption { font-weight: bold; } th { text-align: left; }
img { max-width: 100%; max-height: 410px; }
figure { margin: 8px 0; break-inside: avoid; }
a, u { color: #126c97; }
.tg-spoiler { color: transparent; background: #536773; }
.item > p:first-of-type { display: inline; }
"""

_TEXT_TAGS = {
    "bold": "b", "italic": "i", "underline": "u", "strikethrough": "s",
    "subscript": "sub", "superscript": "sup", "code": "code", "marked": "mark",
    "url": "u", "text_mention": "u", "mention": "u",
}

_MEDIA_NAMES = {
    "photo": "Фото", "animation": "Анимация", "video": "Видео", "audio": "Аудио",
    "document": "Файл", "sticker": "Стикер", "voice": "Голосовое сообщение",
    "voice_note": "Голосовое сообщение", "video_note": "Видеосообщение",
    "live_photo": "Живое фото", "link": "Ссылка", "venue": "Место", "location": "Геопозиция",
}


def rich_text(value) -> str:
    if isinstance(value, str):
        return escape(value)
    if isinstance(value, (tuple, list)):
        return "".join(rich_text(part) for part in value)
    if not value:
        return ""
    kind = value.get("type")
    if kind == "spoiler":
        return "▰▰▰"
    if kind == "button":
        return rich_text(value["button"]["text"])
    text = rich_text(value.get("text") or value.get("alternative_text") or value.get("expression"))
    tag = _TEXT_TAGS.get(kind)
    return f"<{tag}>{text}</{tag}>" if tag else text


def _table(block):
    rows = []
    header = ""
    for row in block["cells"]:
        cells = []
        for cell in row:
            tag = "th" if cell.get("is_header") else "td"
            align = cell.get("align", "left")
            align = align if align in ("left", "center", "right") else "left"
            cells.append(
                f'<{tag} colspan="{int(cell.get("colspan", 1))}" rowspan="{int(cell.get("rowspan", 1))}" '
                f'style="text-align:{align}">{rich_text(cell.get("text"))}</{tag}>'
            )
        line = f'<tr>{"".join(cells)}</tr>'
        if not header and not rows and row and all(c.get("is_header") for c in row):
            header = f"<thead>{line}</thead>"
        else:
            rows.append(line)
    caption = rich_text(block.get("caption"))
    return f'<table><caption>{caption}</caption>{header}<tbody>{"".join(rows)}</tbody></table>'


class ScreenshotContent:
    def __init__(self):
        self.preview_ids: list[str] = []

    def media(self, data):
        for kind, name in _MEDIA_NAMES.items():
            media = data.get(kind)
            if not media:
                continue
            if data.get("has_spoiler") or data.get("has_media_spoiler"):
                return "<p>Вложение под спойлером</p>"
            if kind == "photo":
                preview = min(media, key=lambda p: abs(max(p["width"], p["height"]) - 720))
                label = name
            else:
                preview = media.get("thumbnail")
                if kind == "live_photo" and media.get("photo"):
                    preview = media["photo"][-1]
                if kind == "sticker" and not (media.get("is_video") or media.get("is_animated")):
                    preview = media
                label = media.get("file_name") or media.get("title") or media.get("url") or name
                if kind == "location":
                    label = f'{media["latitude"]}, {media["longitude"]}'
            label = escape(label)
            if preview:
                index = len(self.preview_ids)
                self.preview_ids.append(preview["file_id"])
                return f'<figure><img src="preview:{index}" alt="{label}"></figure>'
            return f"<p>{label}</p>"
        return ""

    def blocks(self, blocks):
        return "".join(self.block(block) for block in blocks)

    def block(self, block):
        kind = block["type"]
        if kind == "table":
            return _table(block)
        if kind == "list":
            items = []
            for item in block["items"]:
                label = escape(item["label"])
                if item.get("has_checkbox"):
                    label = "☑" if item.get("is_checked") else "☐"
                items.append(f'<div class="item">{label} {self.blocks(item["blocks"])}</div>')
            return "".join(items)
        if kind == "divider":
            return "<hr>"
        if kind == "anchor":
            return ""
        if kind == "buttons":
            return "<p>" + "　".join(rich_text(b["text"]) for b in block["buttons"]) + "</p>"

        text = rich_text(block.get("text") or block.get("summary") or block.get("expression"))
        tag = {"heading": "h2", "pre": "pre", "details": "h3", "footer": "small"}.get(kind, "p")
        body = f"<{tag}>{text}</{tag}>" if text else ""
        body += self.blocks(block.get("blocks", []))
        body += self.media(block)
        caption = block.get("caption") or {}
        credit = rich_text(block.get("credit") or caption.get("credit"))
        if caption:
            body += f'<figcaption>{rich_text(caption.get("text"))}</figcaption>'
        if credit:
            body += f"<small>{credit}</small>"
        if kind in ("blockquote", "expandable_blockquote", "pullquote"):
            return f"<blockquote>{body}</blockquote>"
        return body or "<p>Неподдерживаемый блок</p>"

    def poll(self, poll):
        kind = "Викторина" if poll["type"] == "quiz" else "Опрос"
        labels = [kind]
        if poll["is_anonymous"]:
            labels.append("анонимный")
        if poll["allows_multiple_answers"]:
            labels.append("несколько ответов")
        if poll["is_closed"]:
            labels.append("завершён")
        parts = [f'<small>{" · ".join(labels)}</small><h2>{escape(poll["question"])}</h2>']
        parts.append(f'<p>{escape(poll.get("description", ""))}</p>')
        parts.append(self.media(poll.get("media") or {}))
        total = poll["total_voter_count"]
        options = poll["options"]
        counts_known = sum(option.get("voter_count", 0) for option in options) >= total
        for index, option in enumerate(options):
            label = escape(option["text"])
            mark = "✓" if poll["is_closed"] and index in poll.get("correct_option_ids", []) else "○"
            count = option.get("voter_count", 0)
            result = f' · {count}' if counts_known else ""
            if total and counts_known:
                result += f' ({count / total:.0%})'
            parts.append(f'<p>{mark}　{label}<small>{result}</small></p>')
            parts.append(self.media(option.get("media") or {}))
        parts.append(f"<small>Участников: {total}</small>")
        if poll["is_closed"]:
            parts.append(f'<p>{escape(poll.get("explanation", ""))}</p>')
            parts.append(self.media(poll.get("explanation_media") or {}))
        return "".join(parts)

    def message(self, source: Message, *, caption: str | None = None):
        data = source.to_dict()
        rich = data.get("rich_message")
        if rich:
            body = self.blocks(rich["blocks"])
        elif source.poll:
            body = self.poll(data["poll"])
        else:
            text = escape(caption) if caption is not None else source.text_html or source.caption_html
            media = self.media(data)
            paragraph = f"<p>{text}</p>" if text else ""
            body = paragraph + media if source.show_caption_above_media else media + paragraph
        if not body:
            return ""
        sender = source.sender_chat or source.from_user or source.chat
        author = sender.full_name or sender.title
        direction = "rtl" if rich and rich.get("is_rtl") else "auto"
        return f'<header>{escape(author)}</header><main dir="{direction}">{body}</main>'


def render_screenshot(body: str, previews: dict[str, bytes]) -> list[bytes]:
    def fetch_preview(url):
        return URLFetcherResponse(url, previews[url])

    html = HTML(string=f"<style>{_STYLE}</style>{body}", url_fetcher=fetch_preview)
    pdf = html.write_pdf()
    pictures = []
    with _PDFIUM_LOCK, pypdfium2.PdfDocument(pdf) as document:
        for page in document:
            bitmap = page.render(scale=1.8)
            image = bitmap.to_pil().convert("RGB")
            bounds = ImageChops.invert(image).getbbox()
            if bounds:
                image = image.crop((0, 0, image.width, min(image.height, bounds[3] + 26)))
            buf = BytesIO()
            image.save(buf, "PNG")
            pictures.append(buf.getvalue())
            bitmap.close()
            page.close()
    return pictures
