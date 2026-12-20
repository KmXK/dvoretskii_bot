"""Preserve Pinterest originals when choosing a Telegram upload type."""

import asyncio
import logging
import shutil
from dataclasses import dataclass
from itertools import groupby
from pathlib import Path
from urllib.parse import urlsplit

import aiohttp
from PIL import Image, UnidentifiedImageError
from telegram import Message

from steward.features.download.callbacks import download_file, send_media_files
from steward.features.download.image_description import append_image_description, describe_image_files
from steward.features.download.video_cache import MediaKind
from steward.helpers.download_previews import thumbnail_id
from steward.helpers.media import is_video_file, probe_media_streams

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class PinFile:
    path: Path
    kind: MediaKind


def _original_gif_url(info: dict) -> str | None:
    images = info.get("images") or {}
    original = images.get("orig") if isinstance(images, dict) else None
    for thumb in [original, *(info.get("thumbnails") or ())]:
        url = thumb.get("url") if isinstance(thumb, dict) else None
        if not isinstance(url, str):
            continue
        parts = urlsplit(url)
        if (
            parts.scheme == "https"
            and parts.hostname == "i.pinimg.com"
            and parts.path.startswith("/originals/")
            and parts.path.lower().endswith(".gif")
        ):
            return url
    return None


def _is_animated_gif(path: Path) -> bool:
    with path.open("rb") as file:
        if file.read(6) not in {b"GIF87a", b"GIF89a"}:
            return False
    with Image.open(path) as image:
        return image.is_animated


async def prepare_pin_video(path: Path, info: dict | None) -> PinFile:
    # yt-dlp can write an extensionless file even when the response is a GIF.
    if await asyncio.to_thread(_is_animated_gif, path):
        if path.suffix != ".gif":
            path = path.rename(path.with_name(path.name + ".gif"))
        return PinFile(path, "animation")

    url = _original_gif_url(info or {})
    if not url:
        return PinFile(path, "video")
    streams = await probe_media_streams(path)
    if any(stream.get("codec_type") == "audio" for stream in streams):
        return PinFile(path, "video")

    original = path.with_name(path.name + ".original.gif")
    try:
        async with download_file(url, use_proxy=True) as file:
            with original.open("wb") as target:
                await asyncio.to_thread(shutil.copyfileobj, file, target)
        if await asyncio.to_thread(_is_animated_gif, original):
            return PinFile(original, "animation")
    except (OSError, aiohttp.ClientError, ValueError, Image.DecompressionBombError):
        logger.warning("Не удалось прочитать оригинальный GIF Pinterest", exc_info=True)
    # The original may have expired while the silent MP4 rendition still works.
    if any(stream.get("codec_name") == "h264" for stream in streams):
        with path.open("rb") as file:
            if file.read(8)[4:] == b"ftyp":
                if path.suffix != ".mp4":
                    path = path.rename(path.with_name(path.name + ".mp4"))
                return PinFile(path, "animation")
    return PinFile(path, "video")


def _pin_file(path: Path) -> PinFile | None:
    try:
        image = Image.open(path)
    except Image.DecompressionBombError:
        return PinFile(path, "document")
    except UnidentifiedImageError:
        # Stories can include paragraph blocks as separate .txt files.
        return PinFile(path, "video") if is_video_file(path) else None

    with image:
        fmt = image.format
        if getattr(image, "is_animated", False):
            # Telegram accepts GIF animations. Keep other animated formats
            # downloadable with every frame, its timing and its alpha channel.
            kind = "animation" if fmt == "GIF" else "document"
        elif (path.stat().st_size > 10 * 1024 * 1024 or sum(image.size) > 10000
              or max(image.size) > 20 * min(image.size)):
            kind = "document"
        elif ("A" in image.getbands() or "transparency" in image.info) and (
            image.convert("RGBA").getchannel("A").getextrema()[0] < 255
        ):
            kind = "document"
        else:
            kind = "photo" if fmt in {"JPEG", "PNG", "GIF", "WEBP"} else "document"

    # A gallery fallback URL may have a different format than its filename.
    suffix = {"JPEG": ".jpg", "PNG": ".png", "GIF": ".gif", "WEBP": ".webp"}.get(fmt)
    if suffix and path.suffix.lower() != suffix:
        path = path.rename(path.with_name(path.name + suffix))
    return PinFile(path, kind)


async def prepare_pin_files(paths: list[str], metadata: dict | None = None) -> list[PinFile]:
    def inspect_files():
        return [media for path in paths if (media := _pin_file(Path(path))) is not None]

    files = await asyncio.to_thread(inspect_files)
    if len(files) == 1 and files[0].kind == "video" and metadata:
        files[0] = await prepare_pin_video(files[0].path, metadata)
    return files


async def send_pin_files(message: Message, files: list[PinFile], caption: str | None, *, repository=None) -> str | None:
    caption = append_image_description(caption, await describe_image_files(
        [media.path for media in files if media.kind != "video"]
    ))
    preview = None
    # Animations cannot be album items, and documents cannot share a photo album.
    # Flush each consecutive run of ordinary photos/videos in its original place.
    for ordinary, group in groupby(files, lambda media: media.kind in {"photo", "video"}):
        if ordinary:
            thumb = await send_media_files(message, [str(item.path) for item in group], caption=caption, repository=repository)
            preview = preview or thumb
            caption = None
            continue
        for media in group:
            with media.path.open("rb") as source:
                options = dict(
                    caption=caption, parse_mode="HTML" if caption else None,
                    allow_sending_without_reply=True, disable_notification=True,
                )
                if media.kind == "animation":
                    sent = await message.reply_animation(source, **options)
                else:
                    sent = await message.reply_document(source, disable_content_type_detection=True, **options)
            preview = preview or thumbnail_id(sent)
            caption = None
    return preview
