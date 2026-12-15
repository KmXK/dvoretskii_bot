"""Small, request-scoped Telegram image inputs for the butler."""
import asyncio
import base64
import logging
import re
from io import BytesIO
from pathlib import Path
from tempfile import TemporaryDirectory

from PIL import Image, ImageOps
from telethon.tl.types import MessageMediaDocument, MessageMediaPhoto

from steward.helpers.media import PICTURE_TYPES, fetch_tg_file_to, picture
from steward.helpers.openai_provider import configured_keys, generate_image
from steward.helpers.tg_update_helpers import local_reply

logger = logging.getLogger(__name__)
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


async def photo_parts(ctx, sources):
    """Sources are ordered by relevance, starting with the current message."""
    selected = list(sources.items())[:MAX_IMAGES]
    photos = await asyncio.gather(*(load_photo(ctx, msg) for _, msg in selected))
    parts = []
    for (mid, _), data in zip(selected, photos):
        label = f"Фото из сообщения {mid}"
        if not data:
            parts.append({"type": "text", "text": label + " недоступно."})
            continue
        parts.append({"type": "text", "text": label})
        encoded = base64.b64encode(data).decode("ascii")
        parts.append({"type": "image_url", "image_url": {"url": "data:image/jpeg;base64," + encoded}})
    return parts


# This is a local allowlist, not a tool available to the conversation model.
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


def image_request(ctx, question: str) -> bool:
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
    return bool((_CREATE.match(question) or _EDIT.match(question)) and not _EXCLUDE.search(question))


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


async def draw(ctx, question, progress):
    if not configured_keys():
        return await progress.finish("Генерация изображений не настроена.")
    source = direct_photo(ctx.message)
    reference = None
    if source:
        reference = await load_photo(ctx, source)
        if not reference:
            return await progress.finish("Не удалось открыть фото. Пришли его ещё раз в JPEG, PNG или WebP до 8 МБ.")
    elif _EDIT.match(question):
        return await progress.finish("Пришли исходное фото вместе с просьбой или ответь на него.")
    progress.status = "Рисую…"
    image = await generate_image(question, reference)
    if not image:
        return await progress.finish("Не удалось создать изображение. Попробуй позже или измени описание.")
    return await progress.finish_image(image, fallback="Не удалось отправить изображение в Telegram.")
