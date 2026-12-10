import asyncio
from os import environ

from steward.framework import Feature, FeatureContext, on_init, subcommand
from steward.helpers.ai import bind_ai_settings
from steward.helpers.openai_provider import configured_keys


class AiModelFeature(Feature):
    command = "aimodel"
    only_admin = True
    description = "Выбрать модель для AI-команд бота"

    def __init__(self):
        super().__init__()
        self._selection_lock = asyncio.Lock()

    @on_init
    async def load_selection(self):
        bind_ai_settings(self.repository.db)

    def _status(self):
        provider = self.repository.db.ai_provider
        status = f"Основная модель для всех чатов — {provider}."
        if provider == "gpt" and not configured_keys():
            status += " Ключ OpenAI не задан, работает резервная модель команды."
        elif provider in ("grok", "deepseek") and not environ.get("OPENROUTER_KEY"):
            status += " OPENROUTER_KEY не задан, бот попробует резервную модель команды."
        return status

    @subcommand("", description="Посмотреть текущую модель")
    async def view(self, ctx: FeatureContext):
        await ctx.reply(self._status() + "\nСменить модель можно командой "
                        "/aimodel gpt, /aimodel grok или /aimodel deepseek.", markdown=False)

    @subcommand("<provider:str>", description="Выбрать gpt, grok или deepseek")
    async def select(self, ctx: FeatureContext, provider: str):
        provider = provider.lower()
        if provider not in ("gpt", "grok", "deepseek"):
            await self.view(ctx)
            return
        async with self._selection_lock:
            previous = self.repository.db.ai_provider
            self.repository.db.ai_provider = provider
            try:
                await self.repository.save()
            except Exception:
                self.repository.db.ai_provider = previous
                raise
            status = self._status()
        await ctx.reply(status, markdown=False)
