"""Small, request-scoped Telegram image inputs for the butler."""
import asyncio
import base64
import logging
from dataclasses import dataclass, field
from io import BytesIO
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Literal

from PIL import Image, ImageOps
from telethon.tl.types import MessageMediaDocument, MessageMediaPhoto

from steward.helpers.media import PICTURE_TYPES, fetch_tg_file_to, picture, video_attachment
from steward.helpers.openai_provider import configured_keys, generate_image
from steward.helpers.tg_update_helpers import local_reply
from steward.helpers.video_frames import video_collage
from steward.helpers.video_trim import fetch_video_to

logger = logging.getLogger(__name__)
MAX_IMAGES = 3
MAX_BYTES = 8 * 1024 * 1024
_VIDEO_SLOTS = asyncio.Semaphore(2)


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


async def load_telegram_jpeg(bot, file_id):
    with TemporaryDirectory() as directory:
        path = Path(directory) / "photo"
        await fetch_tg_file_to(bot, file_id, path, max_bytes=MAX_BYTES)
        data = path.read_bytes()
    if not data or len(data) > MAX_BYTES:
        raise ValueError("Unsupported image size")
    return await asyncio.to_thread(_jpeg, data)


async def load_photo(ctx, message) -> bytes | None:
    try:
        async with asyncio.timeout(8):
            if history_picture(message):
                if not 0 < message.file.size <= MAX_BYTES:
                    return None
                data = await ctx.client.download_media(message, file=bytes)
            else:
                file, _ = picture(message)
                return await load_telegram_jpeg(ctx.bot, file.file_id)
            if data and len(data) <= MAX_BYTES:
                return await asyncio.to_thread(_jpeg, data)
    except Exception as exc:
        # Telegram download errors can include the bot token.
        logger.warning("Cannot read dialogue image (%s)", type(exc).__name__)
    return None


@dataclass
class EditSources:
    """Only resolve IDs from the photos shown to the agent in this turn."""
    preferred_id: int | None = None
    images: dict[int, bytes | None] = field(default_factory=dict, repr=False)


ImageAction = Literal["create", "edit"]


@dataclass(frozen=True)
class ImageRequest:
    action: ImageAction
    prompt: str
    source_id: int | None = None
    additional: tuple[int, ...] = ()


def jpeg_part(data: bytes):
    encoded = base64.b64encode(data).decode("ascii")
    return {"type": "image_url", "image_url": {"url": "data:image/jpeg;base64," + encoded}}


async def photo_parts(ctx, sources, edit_source=None, *, limit=MAX_IMAGES):
    """Sources are ordered by relevance, starting with the current message."""
    selected = list(sources.items())[:limit]
    photos = await asyncio.gather(*(load_photo(ctx, msg) for _, msg in selected))
    parts = []
    for (mid, _), data in zip(selected, photos):
        label = f"Фото из сообщения {mid}"
        if edit_source is not None:
            edit_source.images[mid] = data
            if mid == edit_source.preferred_id:
                label = "Исходник для правки. " + label
        if not data:
            parts.append({"type": "text", "text": label + " недоступно."})
            continue
        parts.append({"type": "text", "text": label})
        parts.append(jpeg_part(data))
    return parts


def same_topic(current, other):
    topic = current.message_thread_id if current.is_topic_message else 1
    other_topic = other.message_thread_id if getattr(other, "is_topic_message", False) else 1
    return topic == other_topic or other.id == topic


def _direct_media(message, attachment):
    if attachment(message):
        return message
    reply = local_reply(message)
    if reply and same_topic(message, reply) and attachment(reply):
        return reply
    return None


def direct_photo(message):
    return _direct_media(message, picture)


def _animation_id(message):
    fid = getattr(getattr(message, "animation", None), "file_id", None)
    return fid if isinstance(fid, str) else None


def direct_video(message):
    if source := _direct_media(message, video_attachment):
        return source
    reply = local_reply(message)
    if reply and same_topic(message, reply) and _animation_id(reply):
        return reply
    return None


async def load_video_frames(ctx, message) -> tuple[bytes, int] | None:
    try:
        async with asyncio.timeout(22), _VIDEO_SLOTS:
            with TemporaryDirectory(prefix="dialogue_video_") as directory:
                path = Path(directory) / "clip"
                if animation := _animation_id(message):
                    await fetch_tg_file_to(ctx.bot, animation, path, max_bytes=20_000_000)
                else:
                    await fetch_video_to(ctx.bot, ctx.client, message, path)
                return await video_collage(path, timestamps=True)
    except Exception as exc:
        logger.warning("Cannot read dialogue video (%s)", type(exc).__name__)
        return None


async def draw(progress, request: ImageRequest, sources: EditSources):
    if not configured_keys():
        return await progress.finish("Генерация изображений не настроена.")
    reference = None
    if request.action == "edit":
        mid = request.source_id if request.source_id is not None else sources.preferred_id
        if mid not in sources.images:
            return await progress.finish("Не вижу подходящего исходного фото. Уточни, какую картинку изменить.")
        reference = sources.images[mid]
        if request.additional:
            references = [reference, *(sources.images.get(i) for i in request.additional)]
            if not all(references):
                return await progress.finish("Не вижу все исходные фото. Пришли их ещё раз в этой теме.")
            reference = references
        if not reference:
            return await progress.finish("Не удалось открыть фото. Пришли его ещё раз в JPEG, PNG или WebP до 8 МБ.")
    if error := progress.publish_error():
        return await progress.finish(error)
    progress.status = "Рисую…"
    image = await generate_image(request.prompt, reference)
    if not image:
        return await progress.finish("Не удалось создать изображение. Попробуй позже или измени описание.")
    return await progress.finish_image(image, fallback="Не удалось отправить изображение в Telegram.")
