from telegram.ext import ExtBot

from steward.bot.context import CallbackBotContext, ChatBotContext, ReactionBotContext
from steward.data.repository import Repository


class Handler:
    # аккуратно с атрибутом класса, сделал его как значение по умолчанию
    # выносить в конструктор не хочу, чтобы не вызывать super везде
    # но при присвоении значения в дочерних объектах, они создают новый атрибут,
    # а не перезаписывают его тут
    only_for_admin = False
    only_for_chat_admin = False
    listed_in_menu = True

    # initialized externally (# TODO: перепридумать!)
    repository: Repository
    bot: ExtBot[None]

    # to initialize handler
    async def init(self):
        pass

    async def chat(self, context: ChatBotContext) -> bool:
        """Chat message handler"""
        return False

    async def message_edited(self, context: ChatBotContext) -> bool:
        """Called when an existing message in the chat is edited.
        Context's message is the new (edited) version. Return True if handled."""
        return False

    async def callback(self, context: CallbackBotContext) -> bool:
        """Callback handler"""
        return False

    async def reaction(self, context: ReactionBotContext) -> bool:
        """Reaction handler"""
        return False

    def help(self) -> str | None:
        return None

    def prompt(self) -> str | None:
        """AI prompt for command routing — detailed instructions for the AI model."""
        return None

    def available_to(self, ctx) -> bool:
        """Shared visibility for help and agent tools, evaluated against current settings."""
        if self.only_for_admin and not ctx.repository.is_admin(ctx.user_id):
            return False
        if self.only_for_chat_admin and not ctx.repository.is_chat_admin(ctx.user_id, ctx.chat_id):
            return False
        return ctx.repository.is_capability_enabled(ctx.chat_id, type(self))

    @property
    def capability(self) -> str | None:
        from steward.features.registry import capability_of
        return capability_of(self.__class__)