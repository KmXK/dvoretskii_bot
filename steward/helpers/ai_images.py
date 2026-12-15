"""Small, request-scoped Telegram image inputs for the butler."""
import asyncio
import base64
import json
import logging
import re
from dataclasses import dataclass, field
from io import BytesIO
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Literal

from PIL import Image, ImageOps
from telethon.tl.types import MessageMediaDocument, MessageMediaPhoto

from steward.helpers.ai import Model, get_prompt, make_text_query
from steward.helpers.ai_address import BUTLER_ADDRESS
from steward.helpers.media import PICTURE_TYPES, fetch_tg_file_to, picture
from steward.helpers.openai_provider import configured_keys, generate_image
from steward.helpers.tg_update_helpers import local_reply

logger = logging.getLogger(__name__)
INTENT_PROMPT = get_prompt("image_intent")
MAX_IMAGES = 3
MAX_BYTES = 8 * 1024 * 1024


def history_picture(message) -> bool:
    # Telethon's .photo can also be the thumbnail of a web page.
    media = getattr(message, "media", None)
    if getattr(media, "ttl_seconds", None) or getattr(media, "spoiler", False):
        return False
    return isinstance(media, MessageMediaPhoto) or (
        isinstance(media, MessageMediaDocument) and not message.sticker
        and message.document is not None and message.document.mime_type in PICTURE_TYPES
    )


def _jpeg(data: bytes) -> bytes:
    with Image.open(BytesIO(data), formats=("JPEG", "PNG", "WEBP")) as image:
        if image.width * image.height > 24_000_000 or getattr(image, "is_animated", False):
            raise ValueError("Unsupported image")
        image.thumbnail((1600, 1600))
        image = ImageOps.exif_transpose(image)
        output = BytesIO()
        image.convert("RGB").save(output, "JPEG", quality=90)
        return output.getvalue()


async def load_photo(ctx, message) -> bytes | None:
    try:
        async with asyncio.timeout(8):
            if history_picture(message):
                if not 0 < message.file.size <= MAX_BYTES:
                    return None
                data = await ctx.client.download_media(message, file=bytes)
            else:
                file, _ = picture(message)
                with TemporaryDirectory() as directory:
                    path = Path(directory) / "photo"
                    await fetch_tg_file_to(ctx.bot, file.file_id, path, max_bytes=MAX_BYTES)
                    data = path.read_bytes()
            if data and len(data) <= MAX_BYTES:
                return await asyncio.to_thread(_jpeg, data)
    except Exception as exc:
        # Telegram download errors can include the bot token.
        logger.warning("Cannot read dialogue image (%s)", type(exc).__name__)
    return None


@dataclass
class EditSource:
    """Only the nearest attachment on this request's own reply path is editable."""
    message_id: int | None = None
    data: bytes | None = field(default=None, repr=False)


ImageAction = Literal["create", "edit"]


@dataclass(frozen=True)
class ImageRequest:
    action: ImageAction


async def photo_parts(ctx, sources, edit_source=None):
    """Sources are ordered by relevance, starting with the current message."""
    selected = list(sources.items())[:MAX_IMAGES]
    photos = await asyncio.gather(*(load_photo(ctx, msg) for _, msg in selected))
    parts = []
    for (mid, _), data in zip(selected, photos):
        label = f"Фото из сообщения {mid}"
        if edit_source is not None and mid == edit_source.message_id:
            edit_source.data = data
            label = "Исходник для правки. " + label
        if not data:
            parts.append({"type": "text", "text": label + " недоступно."})
            continue
        parts.append({"type": "text", "text": label})
        encoded = base64.b64encode(data).decode("ascii")
        parts.append({"type": "image_url", "image_url": {"url": "data:image/jpeg;base64," + encoded}})
    return parts


# Shortcuts for explicit commands with no need to resolve earlier references.
_CREATE = re.compile(
    r"^(?:пожалуйста[, ]+)?(?:нарисуй(?:те)?|"
    r"(?:сгенерируй|сгенери|создай|сделай)(?:те)?\s+(?:мне\s+)?"
    r"(?:фото(?:графию|чку)?|фотку|картинку|изображение|иллюстрацию|арт|портрет|аватарку|постер))"
    r"[\s,:—-]+\w", re.I,
)
_EDIT = re.compile(
    r"^(?:пожалуйста[, ]+)?(?:(?:перерисуй|дорисуй|"
    r"(?:измени|отредактируй)\s+(?:фото|картинку|изображение))[\s,:—-]+\w|"
    r"(?:(?:замени|поменяй|убери)\s+(?:[^.!?\n]+?\s+)?(?:на|с)|добавь\s+на)\s+"
    r"(?:этом |этой |этого )?(?:фото|фотке|фотки|снимке|снимка|картинке|картинки)\b)", re.I,
)
_EXCLUDE = re.compile(
    r"\b(?:график\w*|диаграмм\w*|статистик\w*|таблиц\w*|промпт\w*|видео|символами|ascii|текстом|словами|"
    r"без (?:генерации|картинки|изображения)|не (?:рисуй|генерируй|создавай)|"
    r"задач\w*|спис\w*|напоминани\w*|только текст\w*|пример команды|объясни как)\b", re.I,
)


def can_request_image(ctx) -> bool:
    msg = ctx.message
    if (
        msg is not ctx.update.message or msg.forward_origin or msg.sender_chat
        or not msg.from_user or msg.from_user.is_bot
        or getattr(ctx.tg_context, "alias_expanded", False) is True
    ):
        return False
    entities = msg.entities if msg.text else msg.caption_entities
    if any(e.type in ("blockquote", "expandable_blockquote", "code", "pre") for e in entities or ()):
        return False
    text = BUTLER_ADDRESS.sub("", msg.text or msg.caption or "").strip()
    text = re.sub(r"^/ai(?:@\w+)?\s+", "", text, flags=re.I)
    if re.match(r"^(?:а\s+)?(?:почему|зачем|объясни|расскажи|как\s+(?:мне|можно))\b", text, re.I):
        return False
    if re.fullmatch(r"[ахпзеha\W]+|да|нет", text, re.I):
        return False
    return bool(text and not _EXCLUDE.search(text))


def image_command(ctx, question: str) -> ImageRequest | None:
    if not can_request_image(ctx):
        return None
    if direct_photo(ctx.message) and (_CREATE.match(question) or _EDIT.match(question)):
        return ImageRequest("edit")
    if not local_reply(ctx.message) and _CREATE.match(question):
        return ImageRequest("create")
    return None


async def verify_image_request(ctx, action: ImageAction) -> ImageRequest:
    """Check intent separately. Never let a model-generated prompt, quote or image authorize spending."""
    if not can_request_image(ctx):
        raise ValueError("Нет прямой просьбы создать или изменить изображение.")
    current = ctx.message.text or ctx.message.caption
    try:
        intent = await make_text_query(
            ctx.user_id, Model.FAST, [("user", json.dumps({"реплика": current}, ensure_ascii=False))],
            INTENT_PROMPT, provider_timeout=10, max_tokens=64,
        )
    except Exception as exc:
        logger.warning("Cannot check image intent (%s)", type(exc).__name__)
        intent = None
    if not isinstance(intent, str) or intent.strip().lower() != action:
        raise ValueError("Генерация не подтверждена текущей репликой. Ответь текстом или уточни просьбу.")
    return ImageRequest(action)


def same_topic(current, other):
    topic = current.message_thread_id if current.is_topic_message else 1
    other_topic = other.message_thread_id if getattr(other, "is_topic_message", False) else 1
    return topic == other_topic or other.id == topic


def direct_photo(message):
    if picture(message):
        return message
    reply = local_reply(message)
    if picture(reply) and same_topic(message, reply):
        return reply
    return None


async def draw(ctx, question, progress, request: ImageRequest, source: EditSource | None = None):
    if not configured_keys():
        return await progress.finish("Генерация изображений не настроена.")
    reference = None
    if request.action == "edit":
        if source is None:
            # Explicit command with a direct attachment, no planner needed.
            message = direct_photo(ctx.message)
            source = EditSource(message.id, await load_photo(ctx, message)) if message else EditSource()
        if source.message_id is None:
            return await progress.finish("Не вижу исходного фото в этой ветке. Пришли его или ответь на него.")
        reference = source.data
        if not reference:
            return await progress.finish("Не удалось открыть фото. Пришли его ещё раз в JPEG, PNG или WebP до 8 МБ.")
    if error := progress.publish_error():
        return await progress.finish(error)
    progress.status = "Рисую…"
    image = await generate_image(question, reference)
    if not image:
        return await progress.finish("Не удалось создать изображение. Попробуй позже или измени описание.")
    return await progress.finish_image(image, fallback="Не удалось отправить изображение в Telegram.")
