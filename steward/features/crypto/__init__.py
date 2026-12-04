import asyncio
import logging

from telegram import InputMediaPhoto
from telegram.error import BadRequest, EndPointNotFound

from steward.framework import Feature, FeatureContext, Keyboard, on_callback, subcommand

from .card import caption, render_photo, widget_html, widget_state
from .market import COINS, LABELS, MarketUnavailable, fetch_snapshot

logger = logging.getLogger(__name__)

_UNAVAILABLE = "Не удалось получить котировки Binance. Попробуйте ещё раз через минуту."


class CryptoFeature(Feature):
    command = "crypto"
    description = "Графики криптовалют в сообщении"
    help_examples = ["«график биткоина» → /crypto", "«эфир за неделю» → /crypto ETH 7d"]

    @subcommand("", description="График Bitcoin за сутки")
    @subcommand("<symbol:str>", description="График по тикеру: " + ", ".join(COINS))
    @subcommand("<symbol:str> <period:str>", description="Период: 1d, 7d или 30d")
    async def show(self, ctx: FeatureContext, symbol: str = "BTC", period: str = "1d"):
        symbol, period = symbol.upper(), period.lower()
        if symbol == "TON":
            symbol = "GRAM"
        if symbol not in COINS or period not in LABELS:
            await ctx.reply("Например, /crypto ETH 7d. Монеты: " + ", ".join(COINS)
                            + ". Периоды: 1d, 7d, 30d.", markdown=False)
            return
        try:
            snapshot = await fetch_snapshot(symbol)
        except MarketUnavailable:
            await ctx.reply(_UNAVAILABLE)
            return
        message = ctx.message
        if message.chat.type == "private":
            refresh = self.cb("crypto:refresh").button("Обновить котировки", symbol=symbol, period=period)
            params = {
                "chat_id": message.chat.id, "html": widget_html(), "width": 360,
                "caption": "При отправке · " + caption(snapshot, period),
                "reply_markup": Keyboard.row(refresh).to_markup().to_dict(),
                "reply_parameters": {"message_id": message.message_id, "allow_sending_without_reply": True},
                **widget_state(snapshot, period),
            }
            if message.is_topic_message:
                params["message_thread_id"] = message.message_thread_id
            try:
                await ctx.bot.do_api_request("sendWidget", api_kwargs=params)
                return
            except (BadRequest, EndPointNotFound) as error:
                logger.warning("Telegram отклонил sendWidget, отправляем график картинкой: %s", error)

        photo = await asyncio.to_thread(render_photo, snapshot, period)
        await message.reply_photo(photo=photo, caption=caption(snapshot, period),
                                  reply_markup=self._photo_keyboard(symbol, period))

    def _photo_keyboard(self, symbol: str, period: str):
        action = self.cb("crypto:photo")
        buttons = [action.button(("↻ " if key == period else "") + label, symbol=symbol, period=key)
                   for key, label in LABELS.items()]
        return Keyboard.row(*buttons).to_markup()

    @on_callback("crypto:photo", schema="<symbol:str>|<period:literal[1d|7d|30d]>")
    @on_callback("crypto:refresh", schema="<symbol:str>|<period:literal[1d|7d|30d]>")
    async def refresh(self, ctx: FeatureContext, symbol: str, period: str):
        query = ctx.callback_query
        if not query.message or symbol not in COINS:
            return
        try:
            snapshot = await fetch_snapshot(symbol)
        except MarketUnavailable:
            await ctx.toast(_UNAVAILABLE, alert=True)
            return
        try:
            if query.data.startswith("crypto:refresh|"):
                await ctx.bot.do_api_request("editMessageWidgetData", api_kwargs={
                    "chat_id": query.message.chat.id, "message_id": query.message.message_id,
                    **widget_state(snapshot, period),
                })
            else:
                photo = await asyncio.to_thread(render_photo, snapshot, period)
                await query.edit_message_media(
                    media=InputMediaPhoto(photo, caption=caption(snapshot, period)),
                    reply_markup=self._photo_keyboard(symbol, period),
                )
        except BadRequest as error:
            if "not modified" not in str(error).lower():
                raise
        await ctx.toast("Котировки актуальны")
