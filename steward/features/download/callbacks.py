import asyncio
import logging
import math
import os
import tempfile
import uuid
from contextlib import ExitStack, asynccontextmanager
from pathlib import Path

import aiohttp
from aiohttp_socks import ProxyConnector
from telegram import (
    InlineKeyboardButton,
    InlineKeyboardMarkup,
    InputFile,
    InputMediaPhoto,
    InputMediaVideo,
    Message,
)

from steward.data.repository import Repository
from steward.features.download import video_summary
from steward.features.download.image_description import (
    append_image_description,
    describe_image_files,
)
from steward.helpers.photo_slideshow import send_photo_slideshow
from steward.helpers.download_previews import thumbnail_id
from steward.helpers.media import ffprobe_duration, is_video_file, media_group_chunks
from steward.helpers.video_trim import trim_video

logger = logging.getLogger("download_controller")

REMOTE_MEDIA_FILE_LIMIT = 250 * 1024 * 1024
REMOTE_MEDIA_TOTAL_LIMIT = 500 * 1024 * 1024
REMOTE_MEDIA_CONCURRENCY = 3


class DownloadBudget:
    def __init__(self, max_bytes: int):
        self._remaining = max_bytes
        self._lock = asyncio.Lock()

    async def consume(self, size: int) -> None:
        async with self._lock:
            if size > self._remaining:
                raise ValueError("общий размер медиа превышает допустимый лимит")
            self._remaining -= size


@asynccontextmanager
async def download_file(
    url: str,
    use_proxy: bool = False,
    request_headers: dict[str, str] | None = None,
    max_bytes: int = REMOTE_MEDIA_FILE_LIMIT,
    budget: DownloadBudget | None = None,
):
    logger.info(f"Скачиваем файл: {url}")
    with tempfile.NamedTemporaryFile("r+b") as file:
        logger.info(f"Создан файл {file.name}")

        connector = None
        if use_proxy and os.environ.get("DOWNLOAD_PROXY"):
            connector = ProxyConnector.from_url(
                os.environ.get("DOWNLOAD_PROXY") or ""
            )

        async with aiohttp.ClientSession(
            connector=connector,
            timeout=aiohttp.ClientTimeout(
                total=180,
                connect=10,
                sock_read=30,
            ),
        ) as session:
            async with session.get(url, headers=request_headers) as response:
                response.raise_for_status()
                content_length = response.content_length
                if content_length is not None and content_length > max_bytes:
                    raise ValueError("размер файла превышает допустимый лимит")

                downloaded = 0
                while True:
                    chunk = await response.content.readany()
                    if not chunk:
                        break

                    downloaded += len(chunk)
                    if downloaded > max_bytes:
                        raise ValueError("размер файла превышает допустимый лимит")
                    if budget is not None:
                        await budget.consume(len(chunk))

                    file.write(chunk)

        logger.info("Файл был скачен")
        file.seek(0)

        try:
            yield file
        except Exception as e:
            logger.exception(e)
            raise


def _build_trans_markup(callback_data: str) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        [[InlineKeyboardButton("Текст", callback_data=callback_data)]]
    )


async def enter_download_contexts(
    contexts: list,
    max_concurrency: int = REMOTE_MEDIA_CONCURRENCY,
) -> list:
    if not contexts:
        return []

    semaphore = asyncio.Semaphore(max_concurrency)

    async def enter(context):
        async with semaphore:
            return await context.__aenter__()

    return await asyncio.gather(
        *[enter(context) for context in contexts],
        return_exceptions=True,
    )


@asynccontextmanager
async def remote_files(medias, *, use_proxy, request_headers=None):
    """Acquire one post with a shared size budget, keeping files alive through delivery."""
    budget = DownloadBudget(REMOTE_MEDIA_TOTAL_LIMIT)
    contexts = [
        download_file(url, use_proxy=use_proxy, request_headers=request_headers, budget=budget)
        for url, _ in medias
    ]
    try:
        results = await enter_download_contexts(contexts)
        errors = [item for item in results if isinstance(item, BaseException)]
        if errors:
            raise BaseExceptionGroup("Media download failed", errors)
        yield results
    finally:
        await asyncio.gather(*(ctx.__aexit__(None, None, None) for ctx in contexts), return_exceptions=True)


async def download_and_send_medias(
    repository: Repository,
    message: Message,
    videos_or_images: list[tuple[str, bool]],
    retries_count: int = 5,
    use_proxy: bool = False,
    caption: str | None = None,
    describe_images: bool = False,
    request_headers: dict[str, str] | None = None,
    transcription_enabled: bool = True,
    time_range: tuple[float, float] | None = None,
):
    async with remote_files(videos_or_images, use_proxy=use_proxy, request_headers=request_headers) as files:
        flags = [video for _, video in videos_or_images]
        if time_range is not None:
            videos = [file for file, video in zip(files, flags) if video]
            if not videos:
                raise ValueError("По ссылке нет видео для обрезки.")
            with tempfile.TemporaryDirectory(prefix="link_clip_") as directory:
                paths = []
                for index, file in enumerate(videos):
                    file.flush()
                    output = Path(directory) / f"clip_{index}.mp4"
                    await trim_video(Path(file.name), output, *time_range)
                    paths.append(str(output))
                return await send_media_files(message, paths, caption=caption)

        # Direct CDN URLs may require headers, so their manual transcription
        # button is optional even when automatic summaries are enabled.
        manual_url = videos_or_images[0][0] if transcription_enabled and flags == [True] else None
        return await send_media_files(
            message, [file.name for file in files], retries_count, caption, describe_images,
            repository=repository, video_flags=flags, manual_url=manual_url,
        )


async def upload_duration(path: Path, duration: float | None) -> int | None:
    if not duration or not math.isfinite(duration) or duration < 0:
        try:
            async with asyncio.timeout(5):
                duration = await ffprobe_duration(path)
        except (OSError, RuntimeError, ValueError, TimeoutError):
            return None
    return math.ceil(duration) if math.isfinite(duration) and duration > 0 else None


async def send_video_file(
    message, path: Path, caption, *, repository=None, manual_url=None,
    filename=None, duration=None, via_ydl=False, is_tiktok=False, **options,
):
    auto = video_summary.enabled(repository, message.chat_id) and video_summary.reserve(path, duration)
    reply_markup = None
    if not auto and manual_url:
        link_id = uuid.uuid4().hex
        repository.db.saved_links.add(link_id, manual_url)
        await repository.save()
        prefix = "" if via_ydl else "no_ydl_"
        reply_markup = _build_trans_markup(f"download:trans|{prefix}{link_id}")

    with path.open("rb") as file:
        sent = await message.reply_video(
            InputFile(file, filename=filename) if filename else file,
            allow_sending_without_reply=True, supports_streaming=True,
            duration=await upload_duration(path, duration),
            caption=caption, parse_mode="HTML" if caption else None,
            reply_markup=reply_markup, **options,
        )
    if auto and sent is not None:
        await video_summary.update_video_caption(sent, path, caption or "", is_tiktok=is_tiktok)
    return sent, auto


async def send_media_files(
    message: Message,
    media_paths: list[str],
    retries_count: int = 5,
    caption: str | None = None,
    describe_images: bool = False,
    *,
    repository: Repository | None = None,
    video_flags: list[bool] | None = None,
    manual_url: str | None = None,
    is_tiktok: bool = False,
):
    paths = [Path(path) for path in media_paths]
    flags = video_flags if video_flags is not None else [is_video_file(path) for path in paths]
    if describe_images:
        description = await describe_image_files([p for p, video in zip(paths, flags) if not video])
        caption = append_image_description(caption, description)

    if len(paths) == 1:
        if flags[0]:
            sent, _ = await send_video_file(
                message, paths[0], caption, repository=repository, manual_url=manual_url,
                disable_notification=True, is_tiktok=is_tiktok,
            )
        else:
            with paths[0].open("rb") as file:
                sent = await message.reply_photo(
                    file, allow_sending_without_reply=True, disable_notification=True,
                    caption=caption, parse_mode="HTML" if caption else None,
                )
        return thumbnail_id(sent)

    with ExitStack() as stack:
        medias = []
        for index, (path, video) in enumerate(zip(paths, flags, strict=True)):
            file = stack.enter_context(path.open("rb"))
            options = dict(caption=caption if index == 0 else None,
                           parse_mode="HTML" if index == 0 and caption else None)
            media = (InputMediaVideo(file, supports_streaming=True, **options)
                     if video else InputMediaPhoto(file, **options))
            medias.append(media)
        return await _send_gallery(message, medias, caption, retries_count, paths, repository, is_tiktok=is_tiktok)


async def _send_gallery(message, medias, caption, retries_count, paths, repository, *, is_tiktok):
    slideshow = await send_photo_slideshow(message, medias, caption)
    if slideshow is not None:
        return thumbnail_id(slideshow)
    preview = None
    groups = media_group_chunks(medias)
    delivered = []
    offset = 0
    for index, group in enumerate(groups):
        for _ in range(retries_count):
            try:
                sent = await message.reply_media_group(
                    group, allow_sending_without_reply=True, disable_notification=True)
            except Exception:
                logging.exception("Ошибка отправки медиагруппы")
                await asyncio.sleep(5)
            else:
                if preview is None:
                    preview = next((thumb for msg in sent if (thumb := thumbnail_id(msg))), None)
                for pos, (media, msg) in enumerate(zip(group, sent)):
                    if isinstance(media, InputMediaVideo):
                        delivered.append((msg, paths[offset + pos], media.caption or ""))
                break
        offset += len(group)
        if index + 1 < len(groups):
            await asyncio.sleep(2)

    # Finish sending all chunks before analysis, outside the upload retry loop.
    if delivered and video_summary.enabled(repository, message.chat_id):
        await asyncio.gather(*(
            video_summary.update_video_caption(msg, path, original, is_tiktok=is_tiktok)
            for msg, path, original in delivered if video_summary.reserve(path)
        ))
    return preview
