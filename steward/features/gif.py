import asyncio
import logging
import subprocess
from contextlib import AsyncExitStack
from dataclasses import dataclass, field
from html import escape
from io import BytesIO
from pathlib import Path
from secrets import token_hex
from tempfile import TemporaryDirectory
from typing import BinaryIO, Literal, get_args

from PIL import Image, ImageOps
from telegram import InputFile, Message, ReplyParameters
from telegram.error import TelegramError

from steward.framework import INITIATOR_ONLY, CommandInput, Feature, FeatureContext, Keyboard, on_callback, subcommand, tool
from steward.helpers.gif_art import message_pages, overlay
from steward.helpers.gif_bubble import write_bubble
from steward.helpers.media import fetch_tg_file_bytes, fetch_tg_file_to, run_ffmpeg, video_attachment
from steward.helpers.screenshot import ScreenshotContent, render_screenshot
from steward.helpers.tg_update_helpers import local_reply
from steward.helpers.video_trim import fetch_video_to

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
_ALIASES = {
    "rainbow": "радуга", "shake": "тряска", "zoom": "приближение",
    "pulse": "пульсация", "imessage": "появление", "apple": "появление",
    "pop": "появление", "none": "нет",
}


def parse_options(text: str, reply: bool) -> tuple[str, Effect | None]:
    parts = text.strip().split(maxsplit=1)
    if not parts:
        return "", None
    prefix = parts[0].lower()
    if prefix == "--":
        return parts[1] if len(parts) > 1 else "", None
    if prefix in _ALIASES or prefix == "появление":
        return parts[1] if len(parts) > 1 else "", _ALIASES.get(prefix, prefix)
    if prefix == "эффект":
        parts = parts[1].split(maxsplit=1) if len(parts) > 1 else []
        if parts:
            parts[0] = _ALIASES.get(parts[0].lower(), parts[0])
    elif not reply or len(parts) > 1 or prefix not in _NAMES:
        return text, None
    if not parts or parts[0].lower() not in _NAMES:
        raise ValueError("Доступные эффекты — приближение, тряска, пульсация, радуга, появление.")
    return parts[1] if len(parts) > 1 else "", parts[0].lower()


def filters_for(effect: Effect, width: int, height: int) -> str:
    if effect == "нет":
        return "fps=16"
    if effect == "радуга":
        return "fps=16,colorbalance=bs=.14:bm=.12,hue=H='2*PI*n/48'"
    x, y = "iw/2-iw/zoom/2", "ih/2-ih/zoom/2"
    if effect == "тряска":
        x += "+0.018*iw*sin(14*PI*on/48)"
        y += "+0.018*ih*sin(20*PI*on/48)"
    return (
        "scale=iw*2:ih*2,format=yuv444p,"
        f"zoompan=z='{_ZOOM[effect]}':x='{x}':y='{y}':d=48:s={width}x{height}:fps=16"
    )


def encode(pictures: list[bytes], effect: Effect = "нет", text_only: bool = False, author: str = "") -> bytes:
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
                write_bubble(root, i, flat, text_only, author)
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
    keyboard: Keyboard | None = None

    async def send(self, message):
        async with self.resources:
            return await message.reply_animation(
                InputFile(self.data, filename="gif.mp4", read_file_handle=False),
                reply_parameters=ReplyParameters(message_id=self.message_id),
                protect_content=self.protected,
                reply_markup=self.keyboard.to_markup() if self.keyboard else None,
            )


def animation_attachment(message):
    if isinstance(getattr(message.animation, "file_id", None), str):
        return message.animation
    if message.document and message.document.mime_type == "image/gif":
        return message.document
    return None


def clip_attachment(message):
    for item in (video_attachment(message), message.video_note, animation_attachment(message)):
        if isinstance(getattr(item, "file_id", None), str):
            return item
    return None


def animation_filter(effect: Effect) -> str:
    if effect == "нет":
        return "null"
    if effect == "радуга":
        return "colorbalance=bs=.14:bm=.12,hue=H='2*PI*t/3'"
    if effect == "тряска":
        x = ".025+.018*sin(14*PI*on/48)"
        y = ".025+.018*sin(20*PI*on/48)"
    else:
        x = y = f"(1-1/({_ZOOM[effect]}))/2"
    # Move the sampled rectangle without changing frame timestamps.
    return (
        f"perspective=x0=W*({x}):y0=H*({y}):x1=W*(1-({x})):y1=H*({y}):"
        f"x2=W*({x}):y2=H*(1-({y})):x3=W*(1-({x})):y3=H*(1-({y})):eval=frame"
    )


async def video_gif(ctx, source, clip, effect: Effect = "нет"):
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
            inputs = (
                "-v", "error", "-nostdin", "-protocol_whitelist", "file",
                "-format_whitelist", "mov,matroska,webm,avi,mpeg,mpegts,gif,flv,ogg",
                "-threads", "2", "-i", str(path), "-map", "0:V:0", "-an",
                "-map_metadata", "-1", "-map_chapters", "-1",
            )
            target = ("-movflags", "+faststart", str(output))
            animation = clip is animation_attachment(source)
            copy_stream = animation and effect == "нет" and clip.mime_type in (None, "video/mp4")
            if copy_stream:
                try:
                    await run_ffmpeg(*inputs, "-c:v", "copy", "-tag:v", "avc1", *target)
                except RuntimeError:
                    copy_stream = False
            if not copy_stream:
                filters = "scale='min(720,iw)':'min(720,ih)':force_original_aspect_ratio=decrease:force_divisible_by=2"
                if animation:
                    filters = animation_filter(effect) + ",pad=ceil(iw/2)*2:ceil(ih/2)*2"
                await run_ffmpeg(
                    *inputs, "-vf", filters, "-c:v", "libx264", "-threads", "2", "-preset", "veryfast",
                    "-crf", "17" if animation else "23", "-pix_fmt", "yuv420p", *target,
                )
        if output.stat().st_size > 50_000_000:
            raise ValueError("GIF получилась больше 50 МБ. Пришли ролик покороче.")
        path.unlink()
        stream = stack.enter_context(output.open("rb"))
        # Keep the file and video slot until Telegram finishes consuming the stream.
        return GifResult(stream, source.message_id, source.has_protected_content is True, stack.pop_all())


@dataclass
class Draft:
    pictures: list[bytes]
    html: str = ""
    length: int = 0
    author: str = ""
    effect: Effect = "нет"
    busy: bool = False
    quoted_text: bool = False
    animation_source: Message | None = None

    def render(self, effect):
        if self.html:
            pages = message_pages(self.html, self.length, self.author if self.quoted_text else "", effect == "появление")
        else:
            pages = self.pictures
        return encode(pages, effect, bool(self.html), self.author)


async def prepare(ctx, text, source):
    original = source or ctx.message
    sender = original.sender_chat or original.from_user or original.chat
    author = sender.full_name or sender.title or ""
    if not source:
        if not text:
            raise ValueError("Ответь /gif на сообщение или напиши /gif Привет")
        return Draft([], escape(text), len(text), author=author)
    doc = source.document
    if source.photo or (doc and doc.mime_type in {"image/png", "image/jpeg", "image/webp", "image/gif"}):
        picture = source.photo[-1] if source.photo else doc
        if (picture.file_size or 0) > 20000000:
            raise ValueError("Пришли картинку как фото или файлом до 20 МБ.")
        raw = await fetch_tg_file_bytes(ctx.bot, picture.file_id)
        caption = escape(text) or (source.caption_html if source is not ctx.message else "")
        return Draft(await asyncio.to_thread(overlay, raw, caption) if caption else [raw], author=author)
    if source.text and not source.to_dict().get("rich_message"):
        html = source.text_html + ("<br>" + escape(text) if text else "")
        return Draft([], html, len(source.text) + len(text), author, quoted_text=True)
    content = ScreenshotContent()
    body = content.message(source, caption="" if source is ctx.message else None)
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
        return Draft([], escape(label + (" " + text if text else "")), len(label) + len(text), author=author)
    if text:
        body += f"<h2>{escape(text)}</h2>"
    previews = {f"preview:{i}": await fetch_tg_file_bytes(ctx.bot, fid)
                for i, fid in enumerate(content.preview_ids)}
    return Draft(await asyncio.to_thread(render_screenshot, body, previews), author=author)


class GifFeature(Feature):
    command = "gif"
    description = "Сделать GIF из видео, картинки или текста"

    custom_help = (
        "Напиши /gif в подписи к файлу или в ответе на сообщение.\n"
        "/gif в ответ на текст — появление в стиле iMessage. Так же работает /gif Привет!\n"
        "Фото — без эффекта. /gif Доброе утро наложит текст поверх фото.\n"
        "GIF — эффекты без подписи. Видео — только ролик без звука, подписи и эффектов.\n"
        "В меню «Эффекты» можно изменить GIF до 15 минут после отправки.\n"
        "/gif none — без эффекта · /gif imessage — появление · /gif zoom — приближение\n"
        "/gif shake — тряска · /gif pulse — пульс · /gif rainbow — радуга\n"
        "/gif rainbow Привет — эффект с текстом. /gif -- help — написать слово «help»."
    )

    def __init__(self):
        super().__init__()
        self._drafts = {}

    def _keyboard(self, initiator, key, effect, expanded=False, animation=False):
        cb = self.cb("gif:fx")

        def button(label, action):
            return cb.button(label, initiator=initiator, key=key, action=action)

        if not expanded:
            return Keyboard.row(button("✨ Эффекты", "open"))
        labels = ["Оригинал", "Зум", "Тряска", "Пульс", "Радуга", "iMessage"]
        choices = [button(("✓ " if name == effect else "") + labels[i], str(i))
                   for i, name in enumerate(_NAMES) if not (animation and name == "появление")]
        return Keyboard.grid([choices[:3], choices[3:], [button("Готово", "done")]])

    def _remember(self, ctx, draft):
        if ctx.chat_id is None:
            return None
        # Bound retained media independently of the number of active chats.
        size = sum(map(len, draft.pictures))
        if size > 24_000_000:
            return None
        while len(self._drafts) >= 64 or sum(row[2] for row in self._drafts.values()) + size > 24_000_000:
            self._drafts.pop(next(iter(self._drafts)))
        key = token_hex(8)
        self._drafts[key] = (ctx.chat_id, draft, size, ctx.user_id)
        asyncio.get_running_loop().call_later(900, self._drafts.pop, key, None)
        return self._keyboard(ctx.user_id, key, draft.effect)

    @on_callback("gif:fx", schema="<initiator:int>|<key:str>|<action:str>", access=INITIATOR_ONLY)
    async def change_effect(self, ctx: FeatureContext, initiator: int, key: str, action: str):
        entry = self._drafts.get(key)
        if not entry or entry[0] != ctx.chat_id or entry[3] != initiator:
            await ctx.toast("Время редактирования истекло. Отправь /gif заново.")
            return
        draft = entry[1]
        if draft.busy:
            await ctx.toast("Эффект ещё применяется")
            return
        if action in ("open", "done"):
            await ctx.toast()
            await ctx.edit_keyboard(self._keyboard(
                initiator, key, draft.effect, action == "open", animation=draft.animation_source is not None,
            ))
            return
        if action not in map(str, range(len(_NAMES))) or _NAMES[int(action)] == draft.effect:
            await ctx.toast()
            return
        effect = _NAMES[int(action)]
        if draft.animation_source is not None and effect == "появление":
            await ctx.toast("iMessage доступен для текста и фото")
            return
        draft.busy = True
        try:
            await ctx.toast("Применяю эффект…")
            keyboard = self._keyboard(initiator, key, effect, True, draft.animation_source is not None)
            if draft.animation_source is not None:
                source = draft.animation_source
                result = await video_gif(ctx, source, animation_attachment(source), effect)
                async with result.resources:
                    data = await asyncio.to_thread(result.data.read)
                    await ctx.edit_animation(data, keyboard)
            else:
                async with _slots:
                    data = await asyncio.to_thread(draft.render, effect)
                await ctx.edit_animation(data, keyboard)
            draft.effect = effect
        except (OSError, ValueError, RuntimeError, TelegramError, subprocess.SubprocessError):
            logger.warning("GIF effect failed", exc_info=True)
            await ctx.reply("Не удалось применить эффект. Попробуй ещё раз.")
        finally:
            draft.busy = False

    @tool(status="Делаю GIF…")
    async def make_gif(self, ctx, text: str = "", effect: Effect = None):
        """Сделать GIF из анимации с эффектами, видео (только ролик без звука, эффектов и подписи), фото, сообщения в ответе или текста.
        text — только запрошенная надпись, оставь пустой для конвертации без дополнений.
        effect — null по умолчанию (iMessage для текста, без эффекта для фото и видео).
        Для явного запроса без эффекта выбери «нет», для iMessage — «появление»."""
        msg = ctx.message
        source = None
        if msg is not None:
            source = msg if msg.photo or msg.document or clip_attachment(msg) else local_reply(msg)
        return await self._make_gif(ctx, source, text, effect)

    async def _make_gif(self, ctx, source, text: str, effect: Effect | None):
        try:
            msg = ctx.message
            if msg is None:
                if not text.strip():
                    raise ValueError("Укажи текст GIF или упомяни бота в ответе на сообщение.")
                async with _slots:
                    draft = Draft([], escape(text), len(text))
                    return GifResult(await asyncio.to_thread(draft.render, effect or "появление"), 0, False)
            if source and source.has_media_spoiler:
                raise ValueError("Не могу сделать GIF из скрытого вложения.")
            if source and (clip := clip_attachment(source)):
                if clip is not animation_attachment(source):
                    return await video_gif(ctx, source, clip)
                if effect == "появление":
                    raise ValueError("iMessage доступен для текста и фото")
                draft = Draft([], effect=effect or "нет", animation_source=source)
                result = await video_gif(ctx, source, clip, draft.effect)
                result.keyboard = self._remember(ctx, draft)
                return result
            async with _slots:
                draft = await prepare(ctx, text.strip(), source)
                draft.effect = effect if effect is not None else ("появление" if draft.html else "нет")
                data = await asyncio.to_thread(draft.render, draft.effect)
            return GifResult(data, (source or msg).message_id, (source or msg).has_protected_content is True,
                             keyboard=self._remember(ctx, draft))
        except (OSError, RuntimeError, TelegramError, subprocess.SubprocessError, Image.DecompressionBombError) as exc:
            logger.warning("GIF conversion failed", exc_info=True)
            raise ValueError("Не удалось сделать GIF из этого сообщения.") from exc

    @subcommand("help", description="Справка по GIF и эффектам")
    async def help_cmd(self, ctx: FeatureContext, _content: CommandInput):
        await ctx.reply(self.custom_help, markdown=False)

    @subcommand(comment=True, description="Текст GIF или подпись к фото", catchall=True)
    async def from_message(self, ctx: FeatureContext, content: CommandInput):
        source = content.current if content.current.attachments else content.reply
        if not source and not content.current.text:
            await self.help_cmd(ctx, content)
            return
        try:
            text, effect = parse_options(content.current.text, source is not None)
            result = await self._make_gif(ctx, source.message if source else None, text, effect)
        except ValueError as exc:
            await ctx.reply(str(exc), markdown=False)
            return
        await result.send(ctx.message)
