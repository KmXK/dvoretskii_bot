import asyncio
import logging
from contextlib import asynccontextmanager
from dataclasses import replace
from weakref import WeakValueDictionary

from telegram import InputMediaPhoto
from telegram.error import BadRequest, EndPointNotFound

from steward.data.models.chat_settings import CryptoPreferences
from steward.framework import Feature, FeatureContext, Keyboard, on_callback, subcommand

from .card import caption, legacy_widget_state, render_photo, widget_html, widget_state
from .market import COINS, LABELS, STYLES, MarketUnavailable, fetch_snapshot

logger = logging.getLogger(__name__)

_UNAVAILABLE = "Не удалось получить котировки Binance. Попробуйте ещё раз через минуту."
_OPTIONS = {"symbol": COINS, "period": LABELS, "style": STYLES}


def _change(field: str, value: str) -> dict[str, str]:
    if field == "refresh" and value == "now":
        return {}
    if field not in _OPTIONS or value not in _OPTIONS[field]:
        raise ValueError("Такого варианта нет")
    return {field: value}


class CryptoFeature(Feature):
    command = "crypto"
    description = "Графики криптовалют в сообщении"
    help_examples = ["«график биткоина» → /crypto BTC", "«эфир за неделю» → /crypto ETH 7d"]

    def __init__(self):
        super().__init__()
        self._chat_locks: WeakValueDictionary[int, asyncio.Lock] = WeakValueDictionary()

    @asynccontextmanager
    async def _selection(self, repository, chat_id: int, changes: dict[str, str]):
        # A tap changes one setting. Serialize read/edit/save per chat so rapid
        # taps on different controls or older cards preserve each other's edits.
        async with self._chat_locks.setdefault(chat_id, asyncio.Lock()):
            settings = repository.chat_settings_for(chat_id)
            previous = settings.crypto
            choice = replace(previous, **changes)
            snapshot = await fetch_snapshot(choice.symbol)
            yield choice, snapshot
            if choice != previous:
                settings.crypto = choice
                try:
                    await repository.save()
                except Exception:
                    settings.crypto = previous
                    raise

    @subcommand("", description="Последний график чата")
    @subcommand("<symbol:str>", description="График по тикеру: " + ", ".join(COINS))
    @subcommand("<symbol:str> <period:str>", description="Период: 1d, 7d или 30d")
    @subcommand("<symbol:str> <period:str> <style:str>", description="Вид: line или candles")
    async def show(self, ctx: FeatureContext, symbol: str | None = None,
                   period: str | None = None, style: str | None = None):
        changes = {}
        if symbol:
            changes["symbol"] = "GRAM" if symbol.upper() == "TON" else symbol.upper()
        if period:
            changes["period"] = period.lower()
        if style:
            changes["style"] = style.lower()
        if any(value not in _OPTIONS[key] for key, value in changes.items()):
            await ctx.reply("Например, /crypto ETH 7d candles. Монеты: " + ", ".join(COINS)
                            + ". Периоды: 1d, 7d, 30d. Вид: line или candles.", markdown=False)
            return
        try:
            async with self._selection(ctx.repository, ctx.chat_id, changes) as (choice, snapshot):
                await self._send(ctx, choice, snapshot)
        except MarketUnavailable:
            await ctx.reply(_UNAVAILABLE)

    async def _send(self, ctx, choice, snapshot):
        message = ctx.message
        if message.chat.type == "private":
            params = {
                "chat_id": message.chat.id, "html": widget_html(), "width": 360, "allow_queries": True,
                "caption": "График криптовалют · Binance Spot · USDT",
                "reply_parameters": {"message_id": message.message_id, "allow_sending_without_reply": True},
                **widget_state(snapshot, choice.period, choice.style),
            }
            if message.is_topic_message:
                params["message_thread_id"] = message.message_thread_id
            try:
                await ctx.bot.do_api_request("sendWidget", api_kwargs=params)
                return
            except (BadRequest, EndPointNotFound) as error:
                logger.warning("Telegram отклонил sendWidget, отправляем график картинкой: %s", error)

        photo = await asyncio.to_thread(render_photo, snapshot, choice.period, choice.style)
        await message.reply_photo(photo=photo, caption=caption(snapshot, choice.period, choice.style),
                                  reply_markup=self._keyboard(choice))

    def _keyboard(self, choice: CryptoPreferences):
        action = self.cb("crypto:pick")

        def options(field, labels):
            return [action.button(("✓ " if getattr(choice, field) == value else "") + label,
                                  field=field, value=value) for value, label in labels.items()]

        coins = options("symbol", {symbol: symbol for symbol in COINS})
        modes = options("style", STYLES)
        refresh = action.button("Обновить", field="refresh", value="now")
        return Keyboard.grid([coins[:4], coins[4:], options("period", LABELS), [*modes, refresh]]).to_markup()

    @on_callback("crypto:pick", schema="<field:str>|<value:str>")
    async def pick(self, ctx: FeatureContext, field: str, value: str):
        try:
            changes = _change(field, value)
        except ValueError as error:
            await ctx.toast(str(error))
            return
        await self._update_photo(ctx, changes)

    async def _update_photo(self, ctx, changes):
        query = ctx.callback_query
        if not query.message:
            return
        try:
            async with self._selection(ctx.repository, query.message.chat.id, changes) as (choice, snapshot):
                photo = await asyncio.to_thread(render_photo, snapshot, choice.period, choice.style)
                try:
                    await query.edit_message_media(
                        media=InputMediaPhoto(photo, caption=caption(snapshot, choice.period, choice.style)),
                        reply_markup=self._keyboard(choice),
                    )
                except BadRequest as error:
                    if "not modified" not in str(error).lower():
                        raise
        except MarketUnavailable:
            await ctx.toast(_UNAVAILABLE, alert=True)
            return
        await ctx.toast()

    @on_callback("crypto:photo", schema="<symbol:str>|<period:literal[1d|7d|30d]>")
    @on_callback("crypto:refresh", schema="<symbol:str>|<period:literal[1d|7d|30d]>")
    async def refresh(self, ctx: FeatureContext, symbol: str, period: str):
        """Handle buttons on cards created before the inline selectors."""
        query = ctx.callback_query
        if not query.message or symbol not in COINS:
            return
        if query.data.startswith("crypto:photo|"):
            await self._update_photo(ctx, {"symbol": symbol, "period": period})
            return
        try:
            snapshot = await fetch_snapshot(symbol)
            await self._edit_widget(ctx.bot, query.message.chat.id, query.message.message_id,
                                    legacy_widget_state(snapshot, period))
        except MarketUnavailable:
            await ctx.toast(_UNAVAILABLE, alert=True)
            return
        await ctx.toast()

    @staticmethod
    async def _edit_widget(bot, chat_id, message_id, state):
        try:
            await bot.do_api_request("editMessageWidgetData", api_kwargs={
                "chat_id": chat_id, "message_id": message_id, **state,
            })
        except BadRequest as error:
            if "not modified" not in str(error).lower():
                raise

    async def widget_update(self, update, context):
        # PTB versions without WidgetQuery preserve the raw field in api_kwargs.
        query = getattr(update, "widget_query", None)
        query = query.to_dict() if query else update.api_kwargs.get("widget_query")
        if not query:
            return
        chat = query.get("chat") or {}
        result = "Не удалось обновить график. Попробуйте ещё раз."
        try:
            if (chat.get("type") != "private" or chat.get("id") != query["from"]["id"]
                    or not query.get("message_id") or not query["data"].startswith("crypto:")
                    or not self.repository.is_capability_enabled(chat["id"], type(self))):
                raise ValueError("Управление графиком недоступно")
            _, field, value = query["data"].split(":")
            changes = _change(field, value)
            async with self._selection(self.repository, chat["id"], changes) as (choice, snapshot):
                await self._edit_widget(context.bot, chat["id"], query["message_id"],
                                        widget_state(snapshot, choice.period, choice.style))
            result = "ok"
        except ValueError:
            result = "Выбор недоступен"
        except MarketUnavailable:
            result = _UNAVAILABLE
        except Exception:
            logger.exception("Не удалось обновить криптографик")
        finally:
            await context.bot.do_api_request("answerWidgetQuery", api_kwargs={
                "widget_query_id": query["id"], "data": result,
            })
