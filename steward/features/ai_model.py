import asyncio
from hashlib import blake2s
from os import environ

from telegram.error import BadRequest

from steward.framework import CommandInput, Feature, FeatureContext, Keyboard, on_callback, on_init, subcommand
from steward.helpers.ai import OPENROUTER_PRESETS, bind_ai_settings
from steward.helpers.openai_provider import REASONING_EFFORT, configured_keys, configured_model
from steward.helpers.openrouter_catalog import CatalogUnavailable, text_models


_MODEL_LABELS = {"gpt": "GPT", "grok": "Grok", "deepseek": "DeepSeek"}
_PAGE_SIZE = 10


def _button_key(model_id: str) -> str:
    # Telegram limits callback_data to 64 bytes. Model IDs may be longer.
    return blake2s(model_id.encode(), digest_size=12).hexdigest()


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
        if provider == "gpt":
            status += f"\n{configured_model()} · reasoning {REASONING_EFFORT}."
            if not configured_keys():
                status += " Ключ OpenAI не задан, работает резервная модель команды."
        elif provider != "gpt" and not environ.get("OPENROUTER_KEY"):
            status += " OPENROUTER_KEY не задан, бот попробует резервную модель команды."
        return status + "\nПоиск моделей OpenRouter — /aimodel search <название или ID>"

    def _keyboard(self, page: int | None = None):
        db = self.repository.db
        selected = db.ai_provider
        action = self.cb("aimodel:select")
        keyboard = Keyboard.row(*(
            action.button(f"✓ {label}" if key == selected else label, provider=key)
            for key, label in _MODEL_LABELS.items()
        ))
        saved = db.ai_openrouter_models
        if page is None:
            page = saved.index(selected) // _PAGE_SIZE if selected in saved else 0
        last_page = max(0, (len(saved) - 1) // _PAGE_SIZE)
        page = max(0, min(page, last_page))
        for model in saved[page * _PAGE_SIZE:(page + 1) * _PAGE_SIZE]:
            label = f"✓ {model}" if model == selected else model
            keyboard.append_row(action.button(label, provider=_button_key(model)))
        nav = self.cb("aimodel:page")
        buttons = []
        if page > 0:
            buttons.append(nav.button("‹ Назад", page=page - 1))
        if page < last_page:
            buttons.append(nav.button("Далее ›", page=page + 1))
        if buttons:
            keyboard.append_row(*buttons)
        return keyboard

    @subcommand("", description="Выбрать модель кнопкой")
    async def view(self, ctx: FeatureContext, _content: CommandInput):
        await ctx.reply(self._status(), keyboard=self._keyboard(), markdown=False)

    @subcommand("<provider:str>", description="Выбрать сохранённую модель")
    async def select(self, ctx: FeatureContext, content: CommandInput, provider: str):
        if provider.lower() in _MODEL_LABELS:
            provider = provider.lower()
        if provider in _MODEL_LABELS or provider in self.repository.db.ai_openrouter_models:
            await self._set_provider(provider)
        await self.view(ctx, content)

    @subcommand("search <query:rest>", description="Найти модели в OpenRouter")
    async def search(self, ctx: FeatureContext, _content: CommandInput, query: str):
        try:
            models = await text_models()
        except CatalogUnavailable as error:
            await ctx.reply(str(error), markdown=False)
            return
        words = query.casefold().split()
        matches = []
        for model, name in models.items():
            searchable = f"{model} {name}".casefold()
            if all(word in searchable for word in words):
                matches.append(model)
        matches.sort(key=lambda model: (model.casefold() != query.casefold(), model))
        if not matches:
            await ctx.reply("Модели не найдены. Попробуйте другое название или ID.", markdown=False)
            return
        action = self.cb("aimodel:add")
        keyboard = Keyboard.column(*(
            action.button(model, key=_button_key(model)) for model in matches[:_PAGE_SIZE]
        ))
        message = "Нажмите на модель, чтобы добавить её в меню и выбрать для всех чатов."
        if len(matches) > _PAGE_SIZE:
            message += f" Показаны первые {_PAGE_SIZE} из {len(matches)}. Можно уточнить запрос."
        await ctx.reply(message, keyboard=keyboard, markdown=False)

    async def _set_provider(self, provider: str):
        async with self._selection_lock:
            db = self.repository.db
            previous = db.ai_provider
            if previous == provider:
                return
            added = provider not in _MODEL_LABELS and provider not in db.ai_openrouter_models
            if added:
                db.ai_openrouter_models.append(provider)
            db.ai_provider = provider
            try:
                await self.repository.save()
            except Exception:
                db.ai_provider = previous
                if added:
                    db.ai_openrouter_models.remove(provider)
                raise

    async def _admin_click(self, ctx):
        if ctx.repository.is_admin(ctx.user_id):
            return True
        await ctx.toast("Выбирать модель может только администратор бота.")
        return False

    async def _edit_menu(self, ctx, page=None):
        try:
            await ctx.edit(self._status(), keyboard=self._keyboard(page), markdown=False)
        except BadRequest as error:
            if "message is not modified" not in str(error).lower():
                raise

    @on_callback("aimodel:page", schema="<page:int>")
    async def page(self, ctx: FeatureContext, page: int):
        if await self._admin_click(ctx):
            await ctx.toast()
            await self._edit_menu(ctx, page)

    @on_callback("aimodel:select", schema="<provider:str>")
    async def pick(self, ctx: FeatureContext, provider: str):
        if not await self._admin_click(ctx):
            return
        if provider not in _MODEL_LABELS:
            provider = next((model for model in self.repository.db.ai_openrouter_models
                             if _button_key(model) == provider), None)
            if provider is None:
                await ctx.toast("Неизвестная модель.")
                return
        await ctx.toast()
        await self._set_provider(provider)
        await self._edit_menu(ctx)

    @on_callback("aimodel:add", schema="<key:str>")
    async def add(self, ctx: FeatureContext, key: str):
        if not await self._admin_click(ctx):
            return
        await ctx.toast()
        try:
            models = await text_models()
        except CatalogUnavailable as error:
            await ctx.reply(str(error), markdown=False)
            return
        model = next((model for model in models if _button_key(model) == key), None)
        if model is None:
            await ctx.reply("Модель исчезла из каталога. Повторите поиск.", markdown=False)
            return
        provider = next((alias for alias, target in OPENROUTER_PRESETS.items() if target == model), model)
        await self._set_provider(provider)
        await self._edit_menu(ctx)
