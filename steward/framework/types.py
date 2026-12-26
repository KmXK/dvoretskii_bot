from dataclasses import dataclass, field
from steward.framework import text as tg_text

from telegram import (
    CallbackQuery,
    ForceReply,
    InputFile,
    InputMediaAnimation,
    InputMediaDocument,
    Message,
    MessageReactionUpdated,
    ReplyParameters,
    Update,
)
from telegram.ext import ContextTypes, ExtBot
from telethon import TelegramClient

from steward.bot.context import (
    BotActionContext,
    CallbackBotContext,
    ChatBotContext,
    ReactionBotContext,
)
from steward.data.repository import Repository
from steward.framework.keyboard import Keyboard
from steward.helpers.tg_update_helpers import get_from_user, get_message
from steward.metrics.base import ContextMetrics


async def send_reply_prompt(bot, chat_id: int, user_id: int, message_id: int, *,
                            question: str, hint: str, placeholder: str,
                            thread_id: int | None = None) -> Message:
    """Open Telegram's reply composer for one user, anchored to the source message."""
    return await bot.send_message(
        chat_id=chat_id, message_thread_id=thread_id,
        reply_parameters=ReplyParameters(message_id=message_id, allow_sending_without_reply=True),
        text=tg_text.join(tg_text.mention(user_id, question), " ", hint),
        parse_mode="HTML", reply_markup=ForceReply(selective=True, input_field_placeholder=placeholder),
    )


@dataclass
class FeatureContext:
    update: Update
    tg_context: ContextTypes.DEFAULT_TYPE
    repository: Repository
    bot: ExtBot[None]
    client: TelegramClient
    metrics: ContextMetrics

    message: Message | None = None
    callback_query: CallbackQuery | None = None
    reaction: MessageReactionUpdated | None = None
    request_cache: dict = field(default_factory=dict, init=False, repr=False, compare=False)

    @property
    def message_reaction(self) -> MessageReactionUpdated | None:
        return self.reaction

    @property
    def chat_id(self) -> int:
        return get_message(self.update).chat.id

    @property
    def user_id(self) -> int:
        user = get_from_user(self.update)
        return user.id

    @property
    def username(self) -> str | None:
        user = get_from_user(self.update)
        return user.username

    @property
    def is_callback(self) -> bool:
        return self.callback_query is not None

    async def reply(
        self,
        text: str,
        *,
        keyboard: Keyboard | None = None,
        html: bool = False,
        markdown: bool = True,
        reply_to_message_id: int | None = None,
        disable_web_page_preview: bool | None = None,
    ) -> Message | None:
        markup = keyboard.to_markup() if keyboard is not None else None
        parse_mode = tg_text.parse_mode(text, html=html, markdown=markdown)

        target = self.message
        if target is None and self.callback_query is not None:
            target = self.callback_query.message
        if target is None:
            return None

        return await target.reply_text(
            text=text,
            reply_markup=markup,
            parse_mode=parse_mode,
            reply_to_message_id=reply_to_message_id,
            disable_web_page_preview=disable_web_page_preview,
        )

    async def reply_photo(self, png: bytes, caption: str) -> Message | None:
        if self.message is None:
            return None
        return await self.message.reply_photo(
            photo=png, caption=caption, parse_mode=tg_text.parse_mode(caption, html=False, markdown=False),
        )

    async def edit(
        self,
        text: str | None = None,
        *,
        keyboard: Keyboard | None = None,
        html: bool = False,
        markdown: bool = True,
    ) -> None:
        if self.callback_query is None or self.callback_query.message is None:
            return
        markup = keyboard.to_markup() if keyboard is not None else None
        parse_mode = tg_text.parse_mode(text, html=html, markdown=markdown)

        if text is None:
            await self.callback_query.edit_message_reply_markup(reply_markup=markup)
        else:
            await self.callback_query.edit_message_text(
                text=text,
                reply_markup=markup,
                parse_mode=parse_mode,
            )

    async def toast(self, text: str | None = None, *, alert: bool = False) -> None:
        if self.callback_query is None:
            return
        await self.callback_query.answer(text=text, show_alert=alert)

    async def edit_keyboard(self, keyboard: Keyboard) -> None:
        if self.callback_query:
            await self.callback_query.edit_message_reply_markup(reply_markup=keyboard.to_markup())

    async def edit_animation(self, data: bytes, keyboard: Keyboard) -> None:
        if self.callback_query:
            await self.callback_query.edit_message_media(
                media=InputMediaAnimation(InputFile(data, filename="gif.mp4")),
                reply_markup=keyboard.to_markup(),
            )

    async def delete_or_clear_keyboard(self) -> None:
        if self.callback_query is None or self.callback_query.message is None:
            return
        try:
            await self.callback_query.message.delete()
        except Exception:
            try:
                await self.callback_query.edit_message_reply_markup(reply_markup=None)
            except Exception:
                pass

    async def send_to(
        self,
        chat_id: int,
        text: str,
        *,
        keyboard: Keyboard | None = None,
        html: bool = False,
        markdown: bool = True,
        reply_to_message_id: int | None = None,
        disable_web_page_preview: bool | None = None,
    ) -> Message:
        markup = keyboard.to_markup() if keyboard is not None else None
        return await tg_text.send_text(
            self.bot, chat_id, text, html=html, markdown=markdown, reply_markup=markup,
            reply_to_message_id=reply_to_message_id,
            disable_web_page_preview=disable_web_page_preview,
        )

    async def send_documents(self, chat_id: int, files: dict[str, bytes]):
        return await self.bot.send_media_group(
            chat_id=chat_id,
            media=[
                InputMediaDocument(media=content, filename=name)
                for name, content in files.items()
            ],
        )

    async def copy_to(
        self,
        chat_id: int,
        from_chat_id: int,
        message_id: int,
        *,
        reply_to_message_id: int | None = None,
        caption: str | None = None,
    ):
        """Copy any message (text, photo, sticker, video, …) into another chat.

        Returns a telegram.MessageId. Unlike forwarding, the copy hides the
        original sender — the bot relays the content as its own message.

        `caption` overrides the copied message's caption (pass "" to drop it);
        leave as None to keep the original caption.
        """
        return await self.bot.copy_message(
            chat_id=chat_id,
            from_chat_id=from_chat_id,
            message_id=message_id,
            reply_to_message_id=reply_to_message_id,
            caption=caption,
        )


def from_chat_context(ctx: ChatBotContext) -> FeatureContext:
    return FeatureContext(
        update=ctx.update,
        tg_context=ctx.tg_context,
        repository=ctx.repository,
        bot=ctx.bot,
        client=ctx.client,
        metrics=ctx.metrics,
        message=ctx.message,
    )


def from_callback_context(ctx: CallbackBotContext) -> FeatureContext:
    return FeatureContext(
        update=ctx.update,
        tg_context=ctx.tg_context,
        repository=ctx.repository,
        bot=ctx.bot,
        client=ctx.client,
        metrics=ctx.metrics,
        callback_query=ctx.callback_query,
    )


def from_reaction_context(ctx: ReactionBotContext) -> FeatureContext:
    return FeatureContext(
        update=ctx.update,
        tg_context=ctx.tg_context,
        repository=ctx.repository,
        bot=ctx.bot,
        client=ctx.client,
        metrics=ctx.metrics,
        reaction=ctx.message_reaction,
    )


def from_action_context(ctx: BotActionContext) -> FeatureContext:
    if isinstance(ctx, ChatBotContext):
        return from_chat_context(ctx)
    if isinstance(ctx, CallbackBotContext):
        return from_callback_context(ctx)
    if isinstance(ctx, ReactionBotContext):
        return from_reaction_context(ctx)
    raise TypeError(f"Unknown context type: {type(ctx).__name__}")
