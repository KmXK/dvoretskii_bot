import asyncio
import logging
import subprocess
from contextlib import AsyncExitStack
from dataclasses import dataclass, field
from html import escape
from io import BytesIO
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import BinaryIO, Literal, get_args

from PIL import Image, ImageOps
from telegram import InputFile, ReplyParameters
from telegram.error import TelegramError

from steward.framework import Feature, FeatureContext, subcommand, tool
from steward.helpers.gif_bubble import write_bubble
from steward.helpers.media import fetch_tg_file_bytes, fetch_tg_file_to, run_ffmpeg, video_attachment
from steward.helpers.video_trim import fetch_video_to
from steward.helpers.screenshot import ScreenshotContent, render_screenshot

logger = logging.getLogger(__name__)
_slots = asyncio.Semaphore(2)
_video_slot = asyncio.Lock()


Effect = Literal["нет", "приближение", "тряска", "пульсация", "радуга", "появление"]
_ZOOM = {
    "приближение": "1+0.015*(1-cos(2*PI*on/48))",
    "пульсация": "1+0.04*(1-cos(6*PI*on/48))",
    "тряска": "1.05",
}
_NAMES = get_args(Effect)


def parse_options(text: str, reply: bool) -> tuple[str, Effect]:
    parts = text.strip().split(maxsplit=1)
    if not parts:
        return "", "нет"
    prefix = parts[0].lower()
    if prefix == "--":
        return parts[1] if len(parts) > 1 else "", "нет"
    if prefix in ("imessage", "apple", "появление"):
        return parts[1] if len(parts) > 1 else "", "появление"
    if prefix == "эффект":
        parts = parts[1].split(maxsplit=1) if len(parts) > 1 else []
    elif not reply or len(parts) > 1 or prefix not in _NAMES[1:]:
        return text, "нет"
    if not parts or parts[0].lower() not in _NAMES:
        raise ValueError("Доступные эффекты — приближение, тряска, пульсация, радуга, появление.")
    return parts[1] if len(parts) > 1 else "", parts[0].lower()


def filters_for(effect: Effect, width: int, height: int) -> str:
    if effect == "нет":
        return "fps=16"
    if effect == "радуга":
        return "fps=16,hue=H='2*PI*n/48'"
    x, y = "iw/2-iw/zoom/2", "ih/2-ih/zoom/2"
    if effect == "тряска":
        x += "+0.018*iw*sin(14*PI*on/48)"
        y += "+0.018*ih*sin(20*PI*on/48)"
    return (
        "scale=iw*2:ih*2,format=yuv444p,"
        f"zoompan=z='{_ZOOM[effect]}':x='{x}':y='{y}':d=48:s={width}x{height}:fps=16"
    )


def encode(pictures: list[bytes], effect: Effect = "нет", text_only: bool = False) -> bytes:
    with TemporaryDirectory() as folder:
        root = Path(folder)
        for i, data in enumerate(pictures):
            with Image.open(BytesIO(data), formats=("PNG", "JPEG", "WEBP", "GIF")) as image:
                if image.width * image.height > 24000000:
                    raise ValueError("Картинка слишком большая. Пришли её как фото.")
                image.thumbnail((720, 720))
                frame = ImageOps.exif_transpose(image).convert("RGBA")
            if effect == "появление":
                flat = Image.new("RGB", frame.size, "white")
                flat.paste(frame, mask=frame.getchannel("A"))
                write_bubble(root, i, flat, text_only)
                continue
            if i == 0:
                width, height = (max(160, n + n % 2) for n in frame.size)
            frame.thumbnail((width, height))
            canvas = Image.new("RGB", (width, height), "white")
            canvas.paste(frame, ((width - frame.width)//2, (height - frame.height)//2), frame)
            canvas.save(root / f"{i}.png")
        if effect == "появление":
            rate, filters = "30", "null"
        else:
            rate, filters = "1/3", filters_for(effect, width, height)
        subprocess.run([
            "ffmpeg", "-v", "error", "-nostdin", "-filter_threads", "1",
            "-framerate", rate, "-i", "%d.png", "-vf", filters, "-an", "-c:v", "libx264",
            "-threads", "2", "-preset", "veryfast", "-pix_fmt", "yuv420p",
            "-movflags", "+faststart", "gif.mp4",
        ], cwd=root, check=True, timeout=40)
        return (root / "gif.mp4").read_bytes()


@dataclass
class GifResult:
    data: bytes | BinaryIO
    message_id: int
    protected: bool
    resources: AsyncExitStack = field(default_factory=AsyncExitStack)

    async def send(self, message):
        async with self.resources:
            return await message.reply_animation(
                InputFile(self.data, filename="gif.mp4", read_file_handle=False),
                reply_parameters=ReplyParameters(message_id=self.message_id),
                protect_content=self.protected,
            )


def clip_attachment(message):
    for item in (video_attachment(message), message.video_note, message.animation):
        if isinstance(getattr(item, "file_id", None), str):
            return item
    return None


async def video_gif(ctx, source, clip):
    async with AsyncExitStack() as stack:
        await stack.enter_async_context(_video_slot)
        folder = stack.enter_context(TemporaryDirectory())
        path = Path(folder) / "source"
        output = Path(folder) / "gif.mp4"
        if video_attachment(source):
            await fetch_video_to(ctx.bot, ctx.client, source, path)
        else:
            await fetch_tg_file_to(ctx.bot, clip.file_id, path, max_bytes=50_000_000)
        async with asyncio.timeout(120):
            await run_ffmpeg(
                "-v", "error", "-nostdin", "-protocol_whitelist", "file",
                "-format_whitelist", "mov,matroska,webm,avi,mpeg,mpegts,gif,flv,ogg",
                "-threads", "2", "-i", str(path), "-map", "0:V:0", "-an",
                "-map_metadata", "-1", "-map_chapters", "-1",
                "-vf", "scale='min(720,iw)':'min(720,ih)':force_original_aspect_ratio=decrease:force_divisible_by=2",
                "-c:v", "libx264", "-threads", "2", "-preset", "veryfast",
                "-pix_fmt", "yuv420p", "-movflags", "+faststart", str(output),
            )
        if output.stat().st_size > 50_000_000:
            raise ValueError("GIF получилась больше 50 МБ. Пришли ролик покороче.")
        path.unlink()
        stream = stack.enter_context(output.open("rb"))
        # Keep the file and video slot until Telegram finishes consuming the stream.
        return GifResult(stream, source.message_id, source.has_protected_content is True, stack.pop_all())


async def prepare(ctx, text, effect, source):
    msg = ctx.message
    content = ScreenshotContent()
    body = ""
    if source:
        doc = source.document
        if source.photo:
            content.preview_ids.append(source.photo[-1].file_id)
        elif doc and doc.mime_type in {"image/png", "image/jpeg", "image/webp", "image/gif"}:
            if (doc.file_size or 0) > 20000000:
                raise ValueError("Пришли картинку как фото или файлом до 20 МБ.")
            content.preview_ids.append(doc.file_id)
        elif source is not msg:
            body = content.message(source)
            if not body:
                if source.dice:
                    label = f"{source.dice.emoji} {source.dice.value}"
                elif source.contact:
                    label = f"Контакт · {source.contact.first_name}"
                elif source.venue:
                    label = source.venue.title
                elif source.game:
                    label = source.game.title
                else:
                    label = f"Сообщение №{source.message_id}"
                body = f"<h2>{escape(label)}</h2>"
        if source is not msg and not body and source.caption_html and not text:
            body = f'<figure><img src="preview:0"></figure><p>{source.caption_html}</p>'
        if content.preview_ids and not body and text:
            body = '<figure><img src="preview:0"></figure>'
    if text:
        body += f'<h2 style="text-align:center;font-size:42px">{escape(text)}</h2>'
    if not body and not content.preview_ids:
        raise ValueError("Ответь /gif на сообщение с текстом или медиа либо напиши /gif Привет")
    text_only = False
    if effect == "появление" and not content.preview_ids:
        plain_reply = source and source.text and not source.to_dict().get("rich_message")
        if plain_reply or not source:
            lines = [source.text_html] if plain_reply else []
            if text:
                lines.append(escape(text))
            body = '<p style="font-size:38px;color:black">' + "<br>".join(lines) + "</p>"
            text_only = True
    previews = {f"preview:{i}": await fetch_tg_file_bytes(ctx.bot, fid)
                for i, fid in enumerate(content.preview_ids)}
    pictures = await asyncio.to_thread(render_screenshot, body, previews) if body else list(previews.values())
    data = await asyncio.to_thread(encode, pictures, effect, text_only)
    return GifResult(data, (source or msg).message_id, (source or msg).has_protected_content is True)


class GifFeature(Feature):
    command = "gif"
    description = "Сделать GIF из видео, картинки или текста"

    help_examples = [
        "/gif — без эффекта, видео без звука и подписи",
        "/gif появление — пузырь в стиле iMessage",
        "/gif тряска — ответом на сообщение",
        "/gif эффект радуга Привет — эффект и надпись",
        "Эффекты — приближение, тряска, пульсация, радуга, появление",
    ]

    @tool(status="Делаю GIF…")
    async def make_gif(self, ctx, text: str = "", effect: Effect = "нет"):
        """Сделать GIF из видео (только ролик без звука, эффектов и подписи), фото, сообщения в ответе или текста.
        text — только запрошенная надпись, оставь пустой для конвертации без дополнений.
        effect — только явно запрошенный эффект, по умолчанию нет. Для стиля Apple или iMessage выбери появление."""
        try:
            msg = ctx.message
            source = msg if msg.photo or msg.document or clip_attachment(msg) else msg.reply_to_message
            if source and source.has_media_spoiler:
                raise ValueError("Не могу сделать GIF из скрытого вложения.")
            if source and (clip := clip_attachment(source)):
                return await video_gif(ctx, source, clip)
            async with _slots:
                return await prepare(ctx, text.strip(), effect, source)
        except (OSError, RuntimeError, TelegramError, subprocess.SubprocessError, Image.DecompressionBombError) as exc:
            logger.warning("GIF conversion failed", exc_info=True)
            raise ValueError("Не удалось сделать GIF из этого сообщения.") from exc

    @subcommand("", description="Ответом на сообщение")
    async def from_reply(self, ctx: FeatureContext):
        await self.from_text(ctx, "")

    @subcommand("<text:rest>", description="Текст GIF или подпись к фото", catchall=True)
    async def from_text(self, ctx: FeatureContext, text: str):
        try:
            text, effect = parse_options(text, ctx.message.reply_to_message is not None)
            result = await self.make_gif(ctx, text, effect)
        except ValueError as exc:
            await ctx.reply(str(exc), markdown=False)
            return
        await result.send(ctx.message)
