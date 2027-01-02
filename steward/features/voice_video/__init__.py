import asyncio
import dataclasses
import logging
import random
import tempfile
import uuid
from functools import partial
from pathlib import Path

from steward.bot.context import ChatBotContext
from steward.features.curse_metric import CurseMetricFeature
from steward.features.voice_video.conversion import create_video_reply
from steward.features.voice_video.transcription import (
    build_speaker_name,
    create_transcription_reply,
    transcribe_voice,
)
from steward.framework import (
    Button,
    CommandInput,
    Feature,
    FeatureContext,
    Keyboard,
    on_callback,
    on_message,
    subcommand,
    tool,
)
from steward.helpers.ai_address import BUTLER_ADDRESS, is_direct_request
from steward.helpers.ai_context import RecordingInput
from steward.helpers.ai_images import same_topic
from steward.helpers.curse_processing import process_transcribed_curse_text
from steward.helpers.message_origin import resolve_message_author
from steward.helpers.tg_update_helpers import local_reply
from steward.helpers.video_frames import video_collage

logger = logging.getLogger(__name__)

_VOICE_PROMPT_PHRASES: tuple[str, ...] = (
    "Слушаю…",
    "Внимательно слушаю…",
    "Приложил ухо…",
    "Ловлю каждое слово…",
    "Тссс, слушаю…",
    "Впитываю речь…",
    "Разбираю каждый звук…",
    "Ща дослушаю…",
    "Настроил уши…",
    "Записываю в блокнотик…",
    "Прокручиваю в голове…",
    "Въезжаю в тему…",
    "Улавливаю вайб…",
    "Готов к разбору…",
    "Весь внимание…",
)


def _voice_prompt_phrase() -> str:
    return random.choice(_VOICE_PROMPT_PHRASES)


_REQUEST_MAX_DURATION_SEC = 15


def _detect_dvoretskii_prefix(text: str) -> str | None:
    """Если расшифровка начинается с «Дворецкий» (опционально
    после «Имя:» из диаризации), возвращает текст для роутера, иначе None."""
    if not text:
        return None
    s = text.strip()
    if BUTLER_ADDRESS.match(s):
        return s
    # Убираем метку говорящего «Имя: ...» если присутствует
    if ":" in s[:60]:
        head, _, rest = s.partition(":")
        if len(head) <= 40 and "\n" not in head:
            s = rest.strip()
    return s if BUTLER_ADDRESS.match(s) else None


@dataclasses.dataclass
class _PendingVoiceRequest:
    file_id: str
    requester_user_id: int
    speaker_user_id: int | None
    speaker_username: str | None
    speaker_fallback_name: str | None
    speaker_first_name: str | None
    is_video_note: bool = False
    duration: int | None = None
    transcribe_clicked: bool = False
    request_clicked: bool = False
    chat_id: int | None = None
    message_id: int | None = None
    reply_id: int | None = None

    @property
    def request_allowed(self) -> bool:
        return (
            self.duration is not None
            and self.duration <= _REQUEST_MAX_DURATION_SEC
        )


def _topic_reply(message):
    reply = local_reply(message)
    return reply if reply and same_topic(message, reply) else None


class _RouterMessageProxy:
    def __init__(self, base_message, from_user, text: str, recording: RecordingInput):
        self._base_message = base_message
        self.from_user = from_user
        self.text = text
        self.entities = ()
        self.recording_input = recording
        self.sender_chat = None if recording.via_button else base_message.sender_chat
        self.reply_to_message = _topic_reply(base_message)
        self.chat = base_message.chat

    def __getattr__(self, name):
        return getattr(self._base_message, name)


class VoiceVideoFeature(Feature):
    command = "voice_to_video"
    description = "Сделать видео-ответ из голосового"

    @tool(status="Расшифровываю запись…")
    async def transcribe_reply(self, ctx):
        """Расшифровать голосовое или кружок, на который пользователь ответил в этой теме."""
        source = local_reply(ctx.message)
        if not source or not same_topic(ctx.message, source):
            raise ValueError("Ответь на запись в этой теме.")
        recording = source.voice or source.video_note
        if not recording or (recording.file_size or 0) > 20 * 1024 * 1024:
            raise ValueError("Нужно голосовое или кружок до 20 МБ.")
        path = await self._resolve_audio_path(ctx, recording.file_id)
        try:
            result = await transcribe_voice(path, source.from_user.full_name if source.from_user else "Автор")
            if not result:
                raise ValueError("Не удалось распознать речь.")
            return {"transcript": result[:5000], "partial": len(result) > 5000}
        finally:
            self._remove_audio_path(path)

    VIDEO_OFFSET_KEY = "stupid_video"
    BG_AUDIO_OFFSET_KEY = "lofi_audio"
    MAX_PENDING_REQUESTS = 200

    def __init__(self):
        super().__init__()
        self._pending: dict[str, _PendingVoiceRequest] = {}

    def _build_actions_keyboard(
        self, request_id: str, pending: _PendingVoiceRequest
    ) -> Keyboard | None:
        cb = self.cb("voice:action")
        row: list[Button] = []
        if not pending.transcribe_clicked:
            row.append(cb.button("Расшифровка", action="transcribe", request_id=request_id))
        if not pending.request_clicked and pending.request_allowed:
            row.append(cb.button("Запрос", action="request", request_id=request_id))
        if not row:
            return None
        rows: list[list[Button]] = [row]
        if not pending.transcribe_clicked:
            rows.append([cb.button("Ничего", action="nothing", request_id=request_id)])
        return Keyboard(rows)

    @subcommand("", description="Сделать видео из голосового сообщения")
    async def voice_to_video_cmd(self, ctx: FeatureContext, content: CommandInput):
        source = next((part.message for part in content.sources if part.message.voice), None)
        if source is None:
            await ctx.reply(
                "Ответь на голосовое сообщение этой командой или напиши её в подписи к нему.",
                markdown=False,
            )
            return
        audio_path: Path | None = None
        try:
            audio_path = await self._resolve_audio_path(ctx, source.voice.file_id)
            await create_video_reply(
                self,
                source,
                audio_path,
                ctx.user_id,
                self.VIDEO_OFFSET_KEY,
                self.BG_AUDIO_OFFSET_KEY,
            )
        except Exception as e:
            logger.exception("voice_to_video command failed: %s", e)
            await ctx.reply("Не удалось сделать видео", markdown=False)
        finally:
            self._remove_audio_path(audio_path)

    @on_message
    async def on_voice(self, ctx: FeatureContext) -> bool:
        message = ctx.message
        if message is None:
            return False
        if message.voice:
            file_id = message.voice.file_id
            duration = message.voice.duration
            is_video_note = False
        elif message.video_note:
            file_id = message.video_note.file_id
            duration = message.video_note.duration
            is_video_note = True
        else:
            return False
        from_user = message.from_user
        if not from_user:
            return False

        request_id = uuid.uuid4().hex
        author = resolve_message_author(message)

        pending = _PendingVoiceRequest(
            file_id=file_id,
            requester_user_id=from_user.id,
            speaker_user_id=author.user_id,
            speaker_username=author.username,
            speaker_fallback_name=author.fallback_name,
            speaker_first_name=author.first_name,
            is_video_note=is_video_note,
            duration=duration,
            chat_id=message.chat.id,
            message_id=message.id,
            reply_id=getattr(_topic_reply(message), "id", None),
            transcribe_clicked=True,
        )
        self._pending[request_id] = pending
        if len(self._pending) > self.MAX_PENDING_REQUESTS:
            self._pending.pop(next(iter(self._pending)))

        keyboard = self._build_actions_keyboard(request_id, pending)
        bot_message = await ctx.reply(
            _voice_prompt_phrase(),
            reply_to_message_id=message.id,
            keyboard=keyboard,
            markdown=False,
        )
        if bot_message is None:
            self._pending.pop(request_id, None)
            return True

        asyncio.create_task(
            self._run_auto_transcription(ctx, request_id, pending, message, bot_message)
        )
        return True

    async def _run_auto_transcription(
        self,
        ctx: FeatureContext,
        request_id: str,
        pending: _PendingVoiceRequest,
        initiator,
        bot_message,
    ) -> None:
        audio_path: Path | None = None
        try:
            audio_path = await self._resolve_audio_path(ctx, pending.file_id)

            speaker_name = build_speaker_name(
                self.repository,
                pending.speaker_user_id,
                pending.speaker_username,
                pending.speaker_fallback_name,
            )
            transcription = await transcribe_voice(audio_path, speaker_name)
            if not transcription:
                self._pending.pop(request_id, None)
                await self._remove_voice_prompt(bot_message)
                return

            await self._process_transcribed_curses(ctx, initiator, transcription)

            ai_text = _detect_dvoretskii_prefix(transcription)
            if not ai_text and pending.request_allowed and is_direct_request(initiator):
                ai_text = transcription.strip().removeprefix(f"{speaker_name}:").strip()
            if ai_text and not ai_text.startswith("/") and not pending.request_clicked:
                if self._pending.get(request_id) is not pending:
                    return
                # Claim the request before awaiting the model so the button cannot duplicate it.
                pending.request_clicked = True
                if await self._route_voice_to_ai(ctx, initiator, ai_text, pending, audio_path):
                    await self._dismiss_prompt(bot_message)
                    return
                pending.request_clicked = False

            def reply_markup_provider():
                kb = self._build_actions_keyboard(request_id, pending)
                return kb.to_markup() if kb is not None else None

            transcription = await create_transcription_reply(
                self.repository,
                initiator,
                audio_path,
                pending.speaker_user_id,
                pending.speaker_username,
                pending.speaker_fallback_name,
                pending.speaker_first_name,
                video_path=audio_path if pending.is_video_note else None,
                edit_message=bot_message,
                reply_markup_provider=reply_markup_provider,
                pretranscribed=transcription,
            )
            if transcription is None:
                self._pending.pop(request_id, None)
                await self._remove_voice_prompt(bot_message)
                return
        except Exception as e:
            logger.exception("Auto-transcription failed: %s", e)
            self._pending.pop(request_id, None)
            await self._remove_voice_prompt(bot_message)
        finally:
            self._remove_audio_path(audio_path)
            if pending.request_clicked or not pending.request_allowed:
                self._pending.pop(request_id, None)

    async def _route_voice_to_ai(
        self, ctx: FeatureContext, initiator, text: str, pending: _PendingVoiceRequest, audio_path: Path,
    ) -> bool:
        callback = ctx.callback_query
        actor = callback.from_user if callback else initiator.from_user
        recording = RecordingInput(
            author=pending.speaker_first_name or pending.speaker_fallback_name or pending.speaker_username,
            duration=pending.duration,
            via_button=callback is not None,
            reply_id=pending.reply_id,
            load_frames=partial(video_collage, audio_path) if pending.is_video_note else None,
        )
        router_message = _RouterMessageProxy(initiator, actor, text, recording)
        chat_context = ChatBotContext(
            ctx.repository,
            ctx.bot,
            ctx.client,
            ctx.update,
            ctx.tg_context,
            ctx.metrics,
            router_message,
        )
        for handler in getattr(self, "_all_handlers", []):
            if handler.__class__.__name__ == "AiRouterHandler":
                try:
                    return bool(await handler.chat(chat_context))
                except Exception as e:
                    logger.exception("voice → AI route failed: %s", e)
                    return False
        return False

    @staticmethod
    async def _dismiss_prompt(bot_message):
        try:
            await bot_message.delete()
        except Exception:
            try:
                await bot_message.edit_reply_markup(reply_markup=None)
            except Exception:
                pass

    @on_callback(
        "voice:action",
        schema="<action:literal[transcribe|request|nothing]>|<request_id:str>",
    )
    async def on_action(self, ctx: FeatureContext, action: str, request_id: str):
        callback_query = ctx.callback_query
        if callback_query is None:
            return
        message = callback_query.message
        pending = self._pending.get(request_id)
        if pending is None or message is None or pending.chat_id != message.chat.id:
            await callback_query.answer(
                "Голосовое уже не активно — отправь новое",
            )
            return

        if action == "nothing":
            await callback_query.answer()
            self._pending.pop(request_id, None)
            try:
                await message.delete()
            except Exception as e:
                logger.warning("Failed to delete voice action menu: %s", e)
                try:
                    await message.edit_reply_markup(reply_markup=None)
                except Exception:
                    pass
            return

        if action == "transcribe":
            if pending.transcribe_clicked:
                await callback_query.answer()  # тихо игнорируем повторный клик
                return
            pending.transcribe_clicked = True
        elif action == "request":
            if pending.request_clicked or not pending.request_allowed:
                await callback_query.answer()  # тихо игнорируем повторный клик
                return
            pending.request_clicked = True

        await callback_query.answer()

        def reply_markup_provider():
            kb = self._build_actions_keyboard(request_id, pending)
            return kb.to_markup() if kb is not None else None

        try:
            await message.edit_reply_markup(reply_markup=reply_markup_provider())
        except Exception as e:
            logger.debug("keyboard update failed: %s", e)

        audio_path: Path | None = None
        try:
            audio_path = await self._resolve_audio_path(ctx, pending.file_id)
            if action == "transcribe":
                initiator = message.reply_to_message
                reply_target = initiator or message
                transcription = await create_transcription_reply(
                    self.repository,
                    reply_target,
                    audio_path,
                    pending.speaker_user_id,
                    pending.speaker_username,
                    pending.speaker_fallback_name,
                    pending.speaker_first_name,
                    video_path=audio_path if pending.is_video_note else None,
                    edit_message=message,
                    reply_markup_provider=reply_markup_provider,
                )
                await self._process_transcribed_curses(ctx, initiator, transcription)
                if transcription is None:
                    self._pending.pop(request_id, None)
                    await self._remove_voice_prompt(message)
                    return
            elif action == "request":
                await self._create_router_request(ctx, audio_path, pending)
            if pending.transcribe_clicked and pending.request_clicked:
                self._pending.pop(request_id, None)
        except Exception as e:
            logger.exception("Error processing voice callback: %s", e)
            self._pending.pop(request_id, None)
            await self._remove_voice_prompt(message)
        finally:
            self._remove_audio_path(audio_path)

    async def _process_transcribed_curses(
        self,
        ctx: FeatureContext,
        source_message,
        transcription: str | None,
    ) -> None:
        await process_transcribed_curse_text(
            self.repository,
            ctx.metrics,
            source_message=source_message,
            text=transcription,
            capability_cls=CurseMetricFeature,
        )

    async def _resolve_audio_path(self, ctx: FeatureContext, file_id: str) -> Path:
        tg_file = await ctx.bot.get_file(file_id)
        if not tg_file.file_path:
            raise Exception("File path is not available")

        suffix = Path(tg_file.file_path).suffix
        with tempfile.NamedTemporaryFile(
            prefix="dvoretskii_voice_",
            suffix=suffix,
            delete=False,
        ) as temporary_file:
            audio_path = Path(temporary_file.name)

        try:
            await tg_file.download_to_drive(custom_path=audio_path)
        except Exception:
            self._remove_audio_path(audio_path)
            raise
        return audio_path

    @staticmethod
    def _remove_audio_path(audio_path: Path | None) -> None:
        if audio_path is None:
            return

        try:
            audio_path.unlink(missing_ok=True)
        except OSError as e:
            logger.warning("Unable to remove temporary voice file %s: %s", audio_path, e)

    async def _remove_voice_prompt(self, message) -> None:
        try:
            await message.delete()
        except Exception as e:
            logger.warning("Unable to remove voice prompt: %s", e)

    async def _create_router_request(
        self, ctx: FeatureContext, audio_path: Path, pending: _PendingVoiceRequest,
    ):
        message = ctx.callback_query.message
        original = _topic_reply(message)
        if original and original.id != pending.message_id:
            return
        transcription = await transcribe_voice(
            audio_path,
            speaker_name=None,
            with_speaker_labels=False,
        )
        if not transcription:
            return
        text = _detect_dvoretskii_prefix(transcription) or f"дворецкий, {transcription.strip()}"
        await self._route_voice_to_ai(ctx, original or message, text, pending, audio_path)
