import asyncio
import math
import re
import tempfile
from pathlib import Path

from telegram import Message
from telegram.error import BadRequest
from telegram.ext import ExtBot
from telethon import TelegramClient

from steward.helpers.media import fetch_tg_file_to, ffprobe_duration, run_ffmpeg, video_attachment

_TIME = r"(?:[0-9]+:[0-5]?[0-9](?:\.[0-9]+)?|[0-9]+(?:\.[0-9]+)?)"
_TIME_RANGE = re.compile(rf"({_TIME})(?:\s*-\s*|\s+)({_TIME})")
_TRIM_SLOTS = asyncio.Semaphore(2)
_VIDEO_MAX_BYTES = 50 * 1024 * 1024


def parse_trim_range(text: str) -> tuple[float, float] | None:
    match = _TIME_RANGE.fullmatch(text.strip())
    if match is None:
        return None

    def seconds(value: str) -> float:
        minutes, separator, remainder = value.partition(":")
        if separator:
            return int(minutes) * 60 + float(remainder)
        return float(minutes)

    return seconds(match[1]), seconds(match[2])


def range_from_link_message(message: Message, url: str) -> tuple[float, float] | None:
    text = getattr(message, "text", None)
    if not isinstance(text, str):
        return None
    remainder = text.replace(url, "", 1).strip()
    result = parse_trim_range(remainder)
    if result is not None:
        validate_trim_range(*result)
    elif remainder and re.fullmatch(r"[0-9:.\s-]+", remainder):
        raise ValueError("Не удалось понять диапазон. Например: 5-10 или 1:20-2:50.")
    return result


def validate_trim_range(start: float, end: float) -> None:
    if not math.isfinite(start) or not math.isfinite(end) or start < 0 or end <= start:
        raise ValueError("Конец фрагмента должен быть больше начала. Например: 1.25-5.8")


async def trim_video(source: Path, output: Path, start: float, end: float) -> None:
    validate_trim_range(start, end)

    duration = await ffprobe_duration(source)
    if start >= duration:
        raise ValueError(f"Начало фрагмента должно быть меньше длины видео ({duration:g} с).")

    await run_ffmpeg(
        "-ss",
        str(start),
        "-threads",
        "2",
        "-i",
        str(source),
        "-t",
        str(min(end, duration) - start),
        "-map",
        "0:v:0",
        "-map",
        "0:a:0?",
        "-vf",
        "scale=trunc(iw/2)*2:trunc(ih/2)*2",
        "-c:v",
        "libx264",
        "-preset",
        "veryfast",
        "-crf",
        "20",
        "-pix_fmt",
        "yuv420p",
        "-c:a",
        "aac",
        "-b:a",
        "128k",
        "-threads",
        "2",
        "-filter_threads",
        "2",
        "-movflags",
        "+faststart",
        str(output),
    )


async def create_trimmed_video_reply(
    bot: ExtBot,
    client: TelegramClient,
    message: Message,
    source_message: Message,
    start: float,
    end: float,
) -> None:
    validate_trim_range(start, end)

    async with _TRIM_SLOTS:
        with tempfile.TemporaryDirectory(prefix="video_trim_") as directory:
            source = Path(directory) / "source.mp4"
            output = Path(directory) / "clip.mp4"
            await fetch_video_to(bot, client, source_message, source)
            await trim_video(source, output, start, end)

            with output.open("rb") as video:
                await message.reply_video(
                    video,
                    filename="clip.mp4",
                    supports_streaming=True,
                )


async def fetch_video_to(
    bot: ExtBot,
    client: TelegramClient,
    message: Message,
    destination: Path,
) -> None:
    video = video_attachment(message)
    if video is None:
        raise ValueError("В сообщении нет видео.")

    if (getattr(video, "file_size", None) or 0) > _VIDEO_MAX_BYTES:
        raise ValueError("Подходит видео размером до 50 МБ.")

    try:
        await fetch_tg_file_to(bot, video.file_id, destination, max_bytes=_VIDEO_MAX_BYTES)
        return
    except BadRequest as error:
        if "file is too big" not in str(error).lower():
            raise

    if client is None or not client.is_connected():
        raise ValueError("Скачивание больших видео временно недоступно. Попробуй позже.")

    async with asyncio.timeout(120):
        source = await client.get_messages(message.chat_id, ids=message.message_id)
        if source is None or (source.video is None and not (message.document and source.document)):
            raise ValueError("Не удалось найти исходное видео.")
        size = getattr(source.file, "size", None)
        if isinstance(size, int) and size > _VIDEO_MAX_BYTES:
            raise ValueError("Подходит видео размером до 50 МБ.")

        await source.download_media(file=str(destination))

    if not destination.is_file():
        raise RuntimeError("Не удалось скачать видео")

    if destination.stat().st_size > _VIDEO_MAX_BYTES:
        raise ValueError("Подходит видео размером до 50 МБ.")


async def trim_audio(source: Path, output: Path, start: float, end: float) -> None:
    validate_trim_range(start, end)
    duration = await ffprobe_duration(source)
    if start >= duration:
        raise ValueError(f"Начало фрагмента должно быть меньше длины аудио ({duration:g} с).")
    await run_ffmpeg("-ss", str(start), "-i", str(source), "-t", str(min(end, duration) - start),
                     "-map", "0:a:0", "-vn", "-c:a", "libmp3lame", "-q:a", "2", str(output))


async def create_trimmed_audio_reply(bot: ExtBot, message: Message, source_message: Message,
                                     start: float, end: float) -> None:
    validate_trim_range(start, end)
    audio = source_message.audio
    if audio.file_size is not None and audio.file_size > _VIDEO_MAX_BYTES:
        raise ValueError("Для обрезки подходит аудио размером до 50 МБ.")
    async with _TRIM_SLOTS:
        with tempfile.TemporaryDirectory(prefix="audio_trim_") as directory:
            source = Path(directory) / "source"
            output = Path(directory) / "clip.mp3"
            await fetch_tg_file_to(bot, audio.file_id, source, max_bytes=_VIDEO_MAX_BYTES)
            await trim_audio(source, output, start, end)
            with output.open("rb") as file:
                await message.reply_audio(file, filename="clip.mp3", title=audio.title,
                                          performer=audio.performer)
