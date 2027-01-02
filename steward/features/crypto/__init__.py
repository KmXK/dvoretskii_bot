import asyncio
import json
import logging
import secrets
from collections import OrderedDict
from contextlib import asynccontextmanager
from dataclasses import dataclass, replace
from typing import Literal
from weakref import WeakValueDictionary

from telegram import InputMediaPhoto
from telegram.error import BadRequest, EndPointNotFound

from steward.data.models.chat_settings import CryptoPreferences
from steward.framework import CommandInput, Button, Feature, FeatureContext, Keyboard, on_callback, on_message, subcommand, tool
from steward.framework.types import send_reply_prompt
from steward.helpers.webapp import get_webapp_deep_link

from .card import caption, chart_widget_state, legacy_widget_state, render_photo, widget_html, widget_state
from .catalog import catalog
from .market import COINS, LABELS, STYLES, MarketUnavailable, date_range, fetch_selected, fetch_snapshot

logger = logging.getLogger(__name__)

_UNAVAILABLE = "Не удалось получить котировки Binance. Попробуйте ещё раз через минуту."
_OPTIONS = {"symbol": COINS, "period": LABELS, "style": STYLES}


@dataclass(frozen=True)
class DatePrompt:
    prompt_id: int
    chart_id: int
    widget: bool
    thread_id: int | None


def _change(field: str, value: str) -> dict[str, str]:
    if field == "refresh" and value == "now":
        return {}
    if field in ("add", "remove") and value in COINS:
        return {field: value}
    if field not in _OPTIONS or value not in _OPTIONS[field]:
        raise ValueError("Такого варианта нет")
    return {field: value}


async def _snapshot(choice: CryptoPreferences):
    name = COINS.get(choice.symbol)
    standard = choice.quote == "USDT" and all(s in COINS for s in [choice.symbol, *choice.comparisons])
    if not standard:
        markets = await catalog()
        for symbol in [choice.symbol, *choice.comparisons]:
            if choice.quote not in markets["pairs"].get(symbol, ()):
                raise MarketUnavailable(f"У Binance нет пары {symbol}/{choice.quote}. Например, /crypto ETH 7d.")
        name = markets["names"].get(choice.symbol)
    if choice.period in ("custom", "1y") or choice.comparisons or not standard:
        snapshot = await fetch_selected(choice)
    else:
        snapshot = await fetch_snapshot(choice.symbol)
    return replace(snapshot, name=name or choice.symbol)


class CryptoFeature(Feature):
    command = "crypto"
    description = "Графики криптовалют в сообщении"
    help_examples = ["«график биткоина» → /crypto BTC", "«эфир за неделю» → /crypto ETH 7d"]

    def __init__(self):
        super().__init__()
        self._prompts: OrderedDict[tuple[int, int], DatePrompt] = OrderedDict()
        self._chat_locks: WeakValueDictionary[int, asyncio.Lock] = WeakValueDictionary()

    @asynccontextmanager
    async def _selection(self, repository, chat_id: int, changes: dict[str, str]):
        # A tap changes one setting. Serialize read/edit/save per chat so rapid
        # taps on different controls or older cards preserve each other's edits.
        async with self._chat_locks.setdefault(chat_id, asyncio.Lock()):
            settings = repository.chat_settings_for(chat_id)
            previous = settings.crypto
            patch = changes.copy()
            added, removed = patch.pop("add", None), patch.pop("remove", None)
            choice = replace(previous, **patch)
            lines = dict.fromkeys(choice.comparisons)
            if added:
                lines[added] = None
            lines.pop(removed, None)
            lines.pop(choice.symbol, None)
            choice = replace(choice, comparisons=list(lines))
            if len(choice.comparisons) > 6:
                raise MarketUnavailable("Можно добавить до шести линий сравнения.")
            yield choice, await _snapshot(choice)
            if choice != previous:
                settings.crypto = choice
                try:
                    await repository.save()
                except Exception:
                    settings.crypto = previous
                    raise

    @staticmethod
    async def quote_snapshot(symbol, period, quote):
        symbol, quote = symbol.upper(), quote.upper()
        if symbol == "TON":
            symbol = "GRAM"
        if not all(s.isascii() and s.isalnum() and len(s) <= 24 for s in (symbol, quote)):
            raise ValueError("Укажи тикеры валют отдельно")
        try:
            return await _snapshot(CryptoPreferences(symbol=symbol, quote=quote, period=period))
        except MarketUnavailable as exc:
            raise ValueError("Котировки временно недоступны") from exc

    @tool(status="Проверяю котировки…")
    async def crypto_quote(self, ctx, symbol: str, period: Literal["1d", "7d", "30d", "1y"] = "1d",
                           quote: str = "USDT"):
        """Цена криптовалюты на Binance, начало, минимум и максимум периода. Пример symbol=BTC, quote=USDT."""
        snapshot = await self.quote_snapshot(symbol, period, quote)
        series = snapshot.series[period]
        return {"symbol": snapshot.symbol, "quote": snapshot.quote, "period": period, "at_unix": snapshot.at,
                "price": series.prices[-1], "open": series.prices[0], "low": series.low, "high": series.high}

    @subcommand("", description="Последний график чата")
    @subcommand("<symbol:str>", description="График по тикеру или паре, например ETH/BTC")
    @subcommand("<symbol:str> <period:str>", description="Период: 1d, 7d, 30d или 1y")
    @subcommand("<symbol:str> <period:str> <style:str>", description="Вид: line или candles")
    async def show(self, ctx: FeatureContext, _content: CommandInput, symbol: str | None = None,
                   period: str | None = None, style: str | None = None):
        changes = {}
        if symbol:
            base, sep, quote = symbol.upper().partition("/")
            changes["symbol"] = "GRAM" if base == "TON" else base
            if sep:
                changes["quote"] = quote
        if period:
            changes["period"] = period.lower()
        if style:
            changes["style"] = style.lower()
        assets = [changes[key] for key in ("symbol", "quote") if key in changes]
        if (any(not asset.isalnum() or len(asset) > 24 for asset in assets)
                or ("period" in changes and changes["period"] not in LABELS)
                or ("style" in changes and changes["style"] not in STYLES)):
            await ctx.reply("Например, /crypto ETH 7d candles или /crypto ADA/BTC. "
                            "Периоды: 1d, 7d, 30d, 1y. Вид: line или candles.", markdown=False)
            return
        try:
            async with self._selection(ctx.repository, ctx.chat_id, changes) as (choice, snapshot):
                await self._send(ctx, choice, snapshot)
        except MarketUnavailable as error:
            await ctx.reply(str(error) or _UNAVAILABLE)

    @subcommand("range <first:str> <last:str>", description="Свой диапазон дат включительно (UTC)")
    async def show_dates(self, ctx, _content: CommandInput, first, last):
        try:
            changes = date_range(first, last)
            async with self._selection(ctx.repository, ctx.chat_id, changes) as (choice, snapshot):
                await self._send(ctx, choice, snapshot)
        except (ValueError, MarketUnavailable) as error:
            await ctx.reply(str(error), markdown=False)

    async def _send(self, ctx, choice, snapshot):
        message = ctx.message
        key = secrets.token_hex(12)

        async def register(sent_id, token):
            if isinstance(sent_id, int):
                settings = ctx.repository.chat_settings_for(ctx.chat_id)
                settings.crypto_cards[str(sent_id)] = token
                await ctx.repository.save()

        if message.chat.type == "private":
            link = get_webapp_deep_link(ctx.bot, f"cr_{ctx.chat_id}_w{key}")
            params = {
                "chat_id": message.chat.id, "width": 360, "allow_queries": True,
                "html": widget_html().replace("'__CRYPTO_SEARCH__'", json.dumps(link or "").replace("<", "\\u003c")),
                "caption": "График криптовалют · Binance Spot",
                "reply_parameters": {"message_id": message.message_id, "allow_sending_without_reply": True},
                **chart_widget_state(snapshot, choice.period, choice.style),
            }
            if message.is_topic_message:
                params["message_thread_id"] = message.message_thread_id
            try:
                result = await ctx.bot.do_api_request("sendWidget", api_kwargs=params)
                sent_id = result.get("message_id") if isinstance(result, dict) else getattr(result, "message_id", None)
                await register(sent_id, "w" + key)
                return
            except (BadRequest, EndPointNotFound) as error:
                logger.warning("Telegram отклонил sendWidget, отправляем график картинкой: %s", error)

        photo = await asyncio.to_thread(render_photo, snapshot, choice.period, choice.style)
        link = get_webapp_deep_link(ctx.bot, f"cr_{ctx.chat_id}_p{key}")
        sent = await message.reply_photo(photo=photo, caption=caption(snapshot, choice.period, choice.style),
                                        reply_markup=self._keyboard(choice, link=link).to_markup())
        await register(sent.message_id, "p" + key)

    def _card_link(self, bot, repository, chat_id, message_id):
        token = repository.chat_settings_for(chat_id).crypto_cards.get(str(message_id))
        return get_webapp_deep_link(bot, f"cr_{chat_id}_{token}") if token else None

    def _keyboard(self, choice: CryptoPreferences, compare=False, link=None):
        action = self.cb("crypto:pick")

        def options(field, labels):
            return [action.button(("✓ " if getattr(choice, field) == value else "") + label,
                                  field=field, value=value) for value, label in labels.items()]

        coins = options("symbol", {symbol: symbol for symbol in COINS})
        if compare and not link:
            lines = []
            for symbol in COINS:
                if symbol == choice.symbol:
                    continue
                selected = symbol in choice.comparisons
                lines.append(action.button(("− " if selected else "+ ") + symbol,
                                           field="remove" if selected else "add", value=symbol))
            return Keyboard.grid([lines[:3], lines[3:], [action.button("Готово", field="menu", value="main")]])
        toggle = action.button(("✓ " if choice.style == "candles" else "○ ") + "Свечи",
                               field="style", value="line" if choice.style == "candles" else "candles")
        dates = action.button(("✓ " if choice.period == "custom" else "") + "Свои даты", field="dates", value="ask")
        compare_button = action.button("± Линии", field="menu", value="compare")
        refresh = action.button("Обновить", field="refresh", value="now")
        if link:
            pickers = [[Button(f"⌕ {choice.symbol}", url=link + "_symbol"),
                        Button(f"Валюта · {choice.quote}", url=link + "_quote")]]
            compare_button = Button("± Линии", url=link + "_lines")
        else:
            pickers = [coins[:4], coins[4:]]
        return Keyboard.grid([*pickers, [*options("period", {"1d": "24 ч", "7d": "7 д", "30d": "30 д", "1y": "1 г"}), dates],
                              [compare_button, toggle, refresh]])

    @on_callback("crypto:pick", schema="<field:str>|<value:str>")
    async def pick(self, ctx: FeatureContext, field: str, value: str):
        msg = ctx.callback_query.message
        if not msg:
            return
        if field == "menu" and value in ("main", "compare"):
            choice = ctx.repository.chat_settings_for(msg.chat.id).crypto
            try:
                link = self._card_link(ctx.bot, ctx.repository, msg.chat.id, msg.message_id)
                await ctx.edit(keyboard=self._keyboard(choice, value == "compare", link))
            except BadRequest as error:
                if "not modified" not in str(error).lower():
                    raise
            await ctx.toast()
            return
        if field == "dates" and value == "ask":
            await self._ask_dates(ctx.bot, msg.chat.id, ctx.user_id, msg.message_id, False,
                                  msg.message_thread_id if msg.is_topic_message else None)
            await ctx.toast()
            return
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
                    link = self._card_link(ctx.bot, ctx.repository, query.message.chat.id, query.message.message_id)
                    await query.edit_message_media(
                        media=InputMediaPhoto(photo, caption=caption(snapshot, choice.period, choice.style)),
                        reply_markup=self._keyboard(choice, bool({"add", "remove"} & changes.keys()), link).to_markup(),
                    )
                except BadRequest as error:
                    if "not modified" not in str(error).lower():
                        raise
        except MarketUnavailable as error:
            await ctx.toast(str(error) or _UNAVAILABLE, alert=True)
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
        except MarketUnavailable as error:
            await ctx.toast(str(error) or _UNAVAILABLE, alert=True)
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

    async def _ask_dates(self, bot, chat_id, user_id, message_id, widget, thread_id=None, hint=""):
        prompt = await send_reply_prompt(
            bot, chat_id, user_id, message_id, thread_id=thread_id, question="Введите две даты",
            hint="через пробел, например 01.03.2025 31.03.2025. Обе даты включены, время UTC."
                 + (" " + hint if hint else ""),
            placeholder="ДД.ММ.ГГГГ ДД.ММ.ГГГГ",
        )
        key = (chat_id, user_id)
        self._prompts[key] = DatePrompt(prompt.message_id, message_id, widget, thread_id)
        self._prompts.move_to_end(key)
        if len(self._prompts) > 1024:
            self._prompts.popitem(last=False)

    @on_message
    async def date_reply(self, ctx):
        msg = ctx.message
        if not msg or not msg.text or not msg.reply_to_message:
            return False
        key = (ctx.chat_id, ctx.user_id)
        prompt = self._prompts.get(key)
        if not prompt or msg.reply_to_message.message_id != prompt.prompt_id:
            return False
        try:
            parts = msg.text.split()
            if len(parts) != 2:
                raise ValueError("Нужны дата начала и дата конца.")
            changes = date_range(*parts)
            async with self._selection(ctx.repository, ctx.chat_id, changes) as (choice, snapshot):
                link = self._card_link(ctx.bot, ctx.repository, ctx.chat_id, prompt.chart_id)
                await self._replace_card(ctx.bot, ctx.chat_id, prompt.chart_id, prompt.widget, choice, snapshot, link)
        except (ValueError, MarketUnavailable) as error:
            await self._ask_dates(ctx.bot, *key, prompt.chart_id, prompt.widget, prompt.thread_id, str(error))
            return True
        if self._prompts.get(key) == prompt:
            del self._prompts[key]
        return True

    async def _replace_card(self, bot, chat_id, message_id, widget, choice, snapshot, link):
        if widget:
            await self._edit_widget(bot, chat_id, message_id,
                                    chart_widget_state(snapshot, choice.period, choice.style))
            return
        photo = await asyncio.to_thread(render_photo, snapshot, choice.period, choice.style)
        try:
            await bot.edit_message_media(
                chat_id=chat_id, message_id=message_id,
                media=InputMediaPhoto(photo, caption=caption(snapshot, choice.period, choice.style)),
                reply_markup=self._keyboard(choice, link=link).to_markup(),
            )
        except BadRequest as error:
            if "not modified" not in str(error).lower():
                raise

    async def apply_search(self, bot, chat_id, message_id, token, changes):
        async with self._selection(self.repository, chat_id, changes) as (choice, snapshot):
            link = get_webapp_deep_link(bot, f"cr_{chat_id}_{token}")
            await self._replace_card(bot, chat_id, message_id, token.startswith("w"), choice, snapshot, link)
        return choice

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
                    or not query.get("message_id") or not query["data"].startswith(("crypto:", "chart:"))
                    or not self.repository.is_capability_enabled(chat["id"], type(self))):
                raise ValueError("Управление графиком недоступно")
            version, field, value = query["data"].split(":")
            settings = self.repository.chat_settings_for(chat["id"])
            if settings.crypto.quote != "USDT" and str(query["message_id"]) not in settings.crypto_cards:
                result = "Откройте /crypto для отображения выбранной валюты."
                return
            if version == "chart" and (field, value) == ("dates", "ask"):
                await self._ask_dates(context.bot, chat["id"], query["from"]["id"], query["message_id"], True)
                result = "ok"
                return
            encode = chart_widget_state if version == "chart" else widget_state
            changes = _change(field, value)
            async with self._selection(self.repository, chat["id"], changes) as (choice, snapshot):
                await self._edit_widget(context.bot, chat["id"], query["message_id"],
                                        encode(snapshot, choice.period, choice.style))
            result = "ok"
        except ValueError:
            result = "Выбор недоступен"
        except MarketUnavailable as error:
            result = str(error) or _UNAVAILABLE
        except Exception:
            logger.exception("Не удалось обновить криптографик")
        finally:
            await context.bot.do_api_request("answerWidgetQuery", api_kwargs={
                "widget_query_id": query["id"], "data": result,
            })
