"""Small, ordered visual references for Telegram stickers and emoji."""
import asyncio
import logging
import subprocess
import sys
from io import BytesIO
from pathlib import Path
from tempfile import TemporaryDirectory

import regex
from async_lru import alru_cache
from PIL import Image
from telethon.tl import functions, types

from steward.helpers.ai_images import jpeg_part, same_topic
from steward.helpers.media import fetch_tg_file_to, run_ffmpeg
from steward.helpers.tg_update_helpers import local_reply

logger = logging.getLogger(__name__)
_MAX_BYTES = 2 << 20
_MAX_ITEMS = 4
_SLOTS = asyncio.Semaphore(2)
_EMOJI = regex.compile(r"\p{Extended_Pictographic}|\p{Regional_Indicator}|\u20e3")


def sticker_of(message):
    sticker = getattr(message, "sticker", None)
    if isinstance(getattr(sticker, "file_id", None), str) or isinstance(sticker, types.Document):
        return sticker


def direct_sticker(message):
    if sticker_of(message):
        return message
    reply = local_reply(message)
    if reply and sticker_of(reply) and same_topic(message, reply):
        return reply


def _emoji(message):
    # Both APIs use UTF-16 offsets. A custom entity replaces its entire fallback glyph.
    text = getattr(message, "raw_text", None)
    if not isinstance(text, str):
        text = getattr(message, "text", None) or getattr(message, "caption", None)
    if not isinstance(text, str):
        return
    entities = getattr(message, "entities", None) or getattr(message, "caption_entities", None)
    custom = {}
    for entity in entities or ():
        if isinstance(entity, types.MessageEntityCustomEmoji):
            custom[entity.offset] = str(entity.document_id)
        elif getattr(entity, "type", None) == "custom_emoji":
            custom[entity.offset] = str(entity.custom_emoji_id)
    offset = 0
    for match in regex.finditer(r"\X", text):
        glyph = match.group()
        if offset in custom or _EMOJI.search(glyph):
            yield match.start() + 1, glyph, custom.get(offset)
        offset += len(glyph.encode("utf-16-le")) // 2


@alru_cache(maxsize=2, ttl=3600)
async def _telegram_emoji(client):
    result = await client(functions.messages.GetStickerSetRequest(
        stickerset=types.InputStickerSetAnimatedEmoji(), hash=0,
    ))
    documents = {doc.id: doc for doc in result.documents}
    return {pack.emoticon.replace("\ufe0f", ""): documents[pack.documents[0]]
            for pack in result.packs if pack.documents and pack.documents[0] in documents}


def _sheet(paths):
    sheet = Image.new("RGB", (256 * len(paths), 256), "#d8dfe6")
    for pos, path in enumerate(paths):
        with Image.open(path, formats=("WEBP", "PNG", "JPEG")) as img:
            if img.width * img.height > 2048**2:
                raise ValueError("Oversized sticker")
            img.thumbnail((256, 256))
            rgba = img.convert("RGBA")
            sheet.paste(rgba, (pos * 256 + (256 - img.width) // 2, (256 - img.height) // 2), rgba)
    buf = BytesIO()
    sheet.save(buf, "JPEG", quality=92)
    return buf.getvalue()


async def _preview(bot, client, asset):
    with TemporaryDirectory(prefix="tg_sticker_") as folder:
        root = Path(folder)
        source = root / "source"
        if isinstance(asset, types.Document):
            if not 0 < asset.size <= _MAX_BYTES:
                raise ValueError("Invalid size")
            source.write_bytes(await client.download_media(asset, file=bytes))
            vector, video = asset.mime_type == "application/x-tgsticker", asset.mime_type == "video/webm"
        else:
            await fetch_tg_file_to(bot, asset.file_id, source, max_bytes=_MAX_BYTES)
            vector = getattr(asset, "is_animated", False) is True
            video = getattr(asset, "is_video", False) is True
        if not 0 < source.stat().st_size <= _MAX_BYTES:
            raise ValueError("Invalid size")
        if vector:
            await asyncio.to_thread(
                subprocess.run, [sys.executable, "-I", str(Path(__file__).with_name("tgs_frame.py")), folder],
                timeout=5, check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
            )
        elif video:
            await run_ffmpeg(
                "-nostdin", "-protocol_whitelist", "file", "-threads", "1", "-f", "matroska",
                "-i", str(source), "-an", "-t", "3", "-frames:v", "9", "-vf",
                "fps=3:round=up,scale=256:256:force_original_aspect_ratio=decrease", str(root / "frame%d.png"),
            )
        else:
            image = await asyncio.to_thread(_sheet, [source])
            return image, 1, image
        paths = sorted(root.glob("frame*.png"))
        if not paths:
            raise ValueError("No frames")
        if len(paths) > 3:
            paths = [paths[0], paths[len(paths) // 2], paths[-1]]
        sheet = await asyncio.to_thread(_sheet, paths)
        sample = await asyncio.to_thread(_sheet, [paths[len(paths) // 2]])
        return sheet, len(paths), sample


async def _read(bot, client, asset, label, sources, mid):
    if asset:
        async with _SLOTS:
            for candidate in (asset, getattr(asset, "thumbnail", None)):
                if not candidate:
                    continue
                try:
                    async with asyncio.timeout(7):
                        image, count, sample = await _preview(bot, client, candidate)
                except Exception as exc:
                    logger.debug("Telegram visual unavailable (%s)", type(exc).__name__)
                    continue
                if candidate is not asset:
                    label += " (только миниатюра)"
                elif count > 1:
                    label += f" ({count} кадра по времени слева направо)"
                if mid and sources is not None:
                    sources.images[mid] = sample
                    if sources.preferred_id is None:
                        sources.preferred_id = mid
                    label += f". Фото из сообщения {mid} для правки"
                return [{"type": "text", "text": label}, jpeg_part(image)]
    return [{"type": "text", "text": label + " — изображение недоступно, не угадывай внешний вид."}]


async def visual_parts(bot, client, messages, sources=None):
    """Only supplied messages are considered. No user or chat lookups."""
    items = {}
    for mid, message in messages.items():
        media = getattr(message, "media", None)
        if any(value is True for value in (getattr(message, "has_protected_content", None),
                getattr(message, "has_media_spoiler", None), getattr(message, "noforwards", None),
                getattr(media, "spoiler", None))) or isinstance(getattr(media, "ttl_seconds", None), int):
            continue
        if sticker := sticker_of(message):
            items["sticker", mid] = (f"Стикер из сообщения {mid}", sticker, mid)
        if len(items) >= _MAX_ITEMS:
            break
        for position, glyph, custom_id in _emoji(message):
            if custom_id:
                key = "custom", custom_id
                title = "Кастомный эмодзи, замена"
            elif client is not None:
                key = "emoji", glyph.replace("\ufe0f", "")
                title = "Анимированный эмодзи Telegram"
            else:
                continue
            label = f"{title} {glyph}, сообщение {mid}, позиция {position}"
            items.setdefault(key, (label, None, None))
            if len(items) >= _MAX_ITEMS:
                break
        if len(items) >= _MAX_ITEMS:
            break
    custom = {}
    ordinary = {}
    if ids := [key for kind, key in items if kind == "custom"]:
        try:
            async with asyncio.timeout(4):
                custom = {str(s.custom_emoji_id): s for s in await bot.get_custom_emoji_stickers(ids)}
        except Exception as exc:
            logger.debug("Custom emoji unavailable (%s)", type(exc).__name__)
    if any(kind == "emoji" for kind, _ in items):
        try:
            async with asyncio.timeout(3):
                ordinary = await _telegram_emoji(client)
        except Exception as exc:
            logger.debug("Telegram emoji unavailable (%s)", type(exc).__name__)
    jobs = []
    for (kind, key), (label, sticker, mid) in items.items():
        if kind == "emoji" and key not in ordinary:
            continue  # The Unicode text is still available to the model.
        asset = sticker or (custom.get(key) if kind == "custom" else ordinary[key])
        jobs.append(_read(bot, client, asset, label, sources, mid))
    return [part for group in await asyncio.gather(*jobs) for part in group]
