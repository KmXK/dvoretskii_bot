import json
import zlib
from unittest.mock import AsyncMock, MagicMock

import pytest
from telegram.error import EndPointNotFound

from steward.features import crypto
from steward.features.crypto.card import caption, render_photo, widget_html, widget_state
from steward.features.crypto.market import MarketUnavailable, parse_klines
from tests.conftest import make_context


HOUR = 3600
NOW = 720 * HOUR + 1700


def candles():
    return [[(i + 1) * HOUR * 1000, 100 + i, 102 + i, 90 + i, 101 + i] for i in range(720)]


@pytest.fixture
def snapshot():
    return parse_klines("ETH", candles(), NOW)


def test_periods_use_hourly_extrema_and_unfinished_candle(snapshot):
    weekly = snapshot.series["7d"]
    assert weekly.start == (720 - 167) * HOUR
    assert weekly.step == 6 * HOUR
    assert weekly.prices == [652, *range(658, 815, 6), 820]
    assert (weekly.low, weekly.high) == (642, 821)
    assert len(snapshot.series["1d"].prices) == 25
    assert len(snapshot.series["30d"].prices) == 31
    assert "820,00 USDT" in caption(snapshot, "7d")


@pytest.mark.parametrize("damage", ["short", "missing", "future", "nan", "zero", "inverted"])
def test_invalid_market_data(damage):
    rows = candles()
    if damage == "short":
        rows.pop()
    elif damage == "missing":
        rows[500][0] -= HOUR * 1000
    elif damage == "future":
        rows[-1][0] += HOUR * 1000
    else:
        rows[0][3] = {"nan": "nan", "zero": 0, "inverted": 300}[damage]
    with pytest.raises(MarketUnavailable):
        parse_klines("ETH", rows, NOW)


def test_widget_fits_telegram_limits():
    rows = candles()
    for row in rows:
        row[1:] = ["0.12345678", "0.23456789", "0.01234567", "0.12345679"]
    state = widget_state(parse_klines("DOGE", rows, NOW), "30d")
    assert all(len(value.encode()) <= 1024 for value in state.values())
    assert json.loads(state["public_data"])["initial"] == "30d"
    assert len(json.loads(state["chat_data"])["prices"]) == 31
    html = widget_html().encode()
    assert len(html) <= 32768 and len(zlib.compress(html, 9)) <= 4096


def test_flat_market_renders_png():
    rows = candles()
    for row in rows:
        row[1:] = [100] * 4
    image = render_photo(parse_klines("BTC", rows, NOW), "7d")
    assert image.startswith(b"\x89PNG")


@pytest.mark.parametrize("chat_type,old_api", [("private", False), ("private", True), ("group", False)])
async def test_command_selects_chart_transport(monkeypatch, snapshot, chat_type, old_api):
    monkeypatch.setattr(crypto, "fetch_snapshot", AsyncMock(return_value=snapshot))
    ctx = make_context("crypto", "eth 7d")
    ctx.message.chat.type = chat_type
    ctx.message.is_topic_message = True
    ctx.message.message_thread_id = 17
    if old_api:
        ctx.bot.do_api_request.side_effect = EndPointNotFound("sendWidget")
    feature = crypto.CryptoFeature()
    feature.repository = ctx.repository
    assert await feature.chat(ctx)
    crypto.fetch_snapshot.assert_awaited_once_with("ETH")
    if chat_type == "private":
        method, = ctx.bot.do_api_request.call_args.args
        params = ctx.bot.do_api_request.call_args.kwargs["api_kwargs"]
        assert method == "sendWidget"
        assert params["message_thread_id"] == 17
        assert json.loads(params["public_data"])["initial"] == "7d"
    if chat_type == "group" or old_api:
        params = ctx.message.reply_photo.call_args.kwargs
        assert params["photo"].startswith(b"\x89PNG")
        assert "7 дней" in params["caption"]
        assert params["reply_markup"].inline_keyboard[0][1].callback_data == "crypto:photo|ETH|7d"
    else:
        ctx.message.reply_photo.assert_not_awaited()


@pytest.mark.parametrize("mode", ["refresh", "photo"])
async def test_callbacks_edit_original(monkeypatch, snapshot, mode):
    monkeypatch.setattr(crypto, "fetch_snapshot", AsyncMock(return_value=snapshot))
    ctx = MagicMock()
    ctx.toast = AsyncMock()
    ctx.bot.do_api_request = AsyncMock()
    query = ctx.callback_query
    query.edit_message_media = AsyncMock()
    query.data = f"crypto:{mode}|ETH|30d"
    query.message.message_id = 14
    await crypto.CryptoFeature().refresh(ctx, "ETH", "30d")
    if mode == "refresh":
        method, = ctx.bot.do_api_request.call_args.args
        params = ctx.bot.do_api_request.call_args.kwargs["api_kwargs"]
        assert method == "editMessageWidgetData" and params["message_id"] == 14
        assert json.loads(params["public_data"])["at"] == NOW
    else:
        assert "30 дней" in query.edit_message_media.call_args.kwargs["media"].caption


async def test_outage_and_unknown_symbol(monkeypatch):
    fetch = AsyncMock(side_effect=MarketUnavailable)
    monkeypatch.setattr(crypto, "fetch_snapshot", fetch)
    ctx = MagicMock()
    ctx.reply, ctx.toast = AsyncMock(), AsyncMock()
    feature = crypto.CryptoFeature()
    await feature.show(ctx, "OTHER")
    fetch.assert_not_awaited()
    assert "/crypto ETH 7d" in ctx.reply.call_args.args[0]
    await feature.show(ctx)
    await feature.refresh(ctx, "BTC", "1d")
    assert "Binance" in ctx.reply.call_args.args[0]
    assert ctx.toast.call_args.kwargs["alert"]
    ctx.callback_query.edit_message_media.assert_not_called()


async def test_old_ton_symbol_requests_current_pair(monkeypatch):
    fetch = AsyncMock(side_effect=MarketUnavailable)
    monkeypatch.setattr(crypto, "fetch_snapshot", fetch)
    ctx = MagicMock()
    ctx.reply = AsyncMock()
    await crypto.CryptoFeature().show(ctx, "ton")
    fetch.assert_awaited_once_with("GRAM")
