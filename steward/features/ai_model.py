import asyncio
from os import environ

from telegram.error import BadRequest

from steward.framework import Feature, FeatureContext, Keyboard, on_callback, on_init, subcommand
from steward.helpers.ai import bind_ai_settings
from steward.helpers.openai_provider import configured_keys


_MODEL_LABELS = {"gpt": "GPT", "grok": "Grok", "deepseek": "DeepSeek"}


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
        status = f"Основная модель для всех чатов — {_MODEL_LABELS.get(provider, provider)}."
        if provider == "gpt" and not configured_keys():
            status += " Ключ OpenAI не задан, работает резервная модель команды."
        elif provider in ("grok", "deepseek") and not environ.get("OPENROUTER_KEY"):
            status += " OPENROUTER_KEY не задан, бот попробует резервную модель команды."
        return status

    def _keyboard(self):
        selected = self.repository.db.ai_provider
        action = self.cb("aimodel:select")
        return Keyboard.row(*(
            action.button(f"✓ {label}" if key == selected else label, provider=key)
            for key, label in _MODEL_LABELS.items()
        ))

    @subcommand("", description="Выбрать модель кнопкой")
    async def view(self, ctx: FeatureContext):
        await ctx.reply(self._status(), keyboard=self._keyboard(), markdown=False)

    @subcommand("<provider:str>", description="Выбрать gpt, grok или deepseek")
    async def select(self, ctx: FeatureContext, provider: str):
        provider = provider.lower()
        if provider in _MODEL_LABELS:
            await self._set_provider(provider)
        await self.view(ctx)

    async def _set_provider(self, provider: str):
        async with self._selection_lock:
            previous = self.repository.db.ai_provider
            if previous == provider:
                return
            self.repository.db.ai_provider = provider
            try:
                await self.repository.save()
            except Exception:
                self.repository.db.ai_provider = previous
                raise

    @on_callback("aimodel:select", schema="<provider:str>")
    async def pick(self, ctx: FeatureContext, provider: str):
        if not ctx.repository.is_admin(ctx.user_id):
            await ctx.toast("Выбирать модель может только администратор бота.")
            return
        if provider not in _MODEL_LABELS:
            await ctx.toast("Неизвестная модель.")
            return
        await ctx.toast()
        await self._set_provider(provider)
        try:
            await ctx.edit(self._status(), keyboard=self._keyboard(), markdown=False)
        except BadRequest as error:
            if "message is not modified" not in str(error).lower():
                raise
