import asyncio
import json
from base64 import b64decode
from struct import iter_unpack
import zlib
from unittest.mock import AsyncMock, MagicMock

import pytest
from telegram import Update
from telegram.error import EndPointNotFound

from steward.data.models.chat_settings import CryptoPreferences
from steward.data.repository import JsonFileStorage, Repository

from steward.features import crypto
from steward.features.crypto.card import caption, render_photo, widget_html, widget_state
from steward.features.crypto.market import MarketUnavailable, parse_klines
from tests.conftest import make_context, make_repository


HOUR = 3600
NOW = 720 * HOUR + 1700


def candles():
    return [[(i + 1) * HOUR * 1000, 100 + i, 102 + i, 90 + i, 101 + i] for i in range(720)]


@pytest.fixture
def snapshot():
    return parse_klines("ETH", candles(), NOW)


def test_periods_use_hourly_extrema_and_unfinished_candle(snapshot):
    weekly = snapshot.series["7d"]
    assert weekly.start == (720 - 27 * 6) * HOUR
    assert weekly.step == 6 * HOUR
    assert weekly.prices == [657, *range(663, 820, 6), 820]
    assert (weekly.low, weekly.high) == (647, 821)
    assert weekly.bars[0] == (657, 664, 647, 663)
    assert weekly.bars[-1] == (819, 821, 809, 820)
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
    state = widget_state(parse_klines("DOGE", rows, NOW), "30d", "candles")
    assert all(len(value.encode()) <= 1024 for value in state.values())
    meta = json.loads(state["public_data"])
    assert (meta["period"], meta["style"]) == ("30d", "candles")
    assert list(iter_unpack(">dd", b64decode(state["chat_data"]))) == [(0.23456789, 0.01234567)] * 30
    assert list(iter_unpack(">dd", b64decode(meta["openClose"]))) == [(0.12345678, 0.12345679)] * 30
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
        assert params["allow_queries"]
        assert json.loads(params["public_data"])["period"] == "7d"
    if chat_type == "group" or old_api:
        params = ctx.message.reply_photo.call_args.kwargs
        assert params["photo"].startswith(b"\x89PNG")
        assert "7 дней" in params["caption"]
        assert params["reply_markup"].inline_keyboard[0][1].callback_data == "crypto:pick|symbol|ETH"
    else:
        ctx.message.reply_photo.assert_not_awaited()


@pytest.mark.parametrize("mode", ["refresh", "photo"])
async def test_callbacks_edit_original(monkeypatch, snapshot, mode):
    monkeypatch.setattr(crypto, "fetch_snapshot", AsyncMock(return_value=snapshot))
    ctx = MagicMock()
    ctx.repository = make_repository()
    ctx.chat_id = 17
    ctx.callback_query.message.chat.id = 17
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
    ctx.repository = make_repository()
    ctx.chat_id = 17
    ctx.callback_query.message.chat.id = 17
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
    ctx.repository = make_repository()
    ctx.chat_id = 17
    ctx.callback_query.message.chat.id = 17
    ctx.reply = AsyncMock()
    await crypto.CryptoFeature().show(ctx, "ton")
    fetch.assert_awaited_once_with("GRAM")


def widget_query(action, chat_id=17):
    return Update.de_json({"update_id": 1, "widget_query": {
        "id": "test", "from": {"id": chat_id, "is_bot": False, "first_name": "A"},
        "chat": {"id": chat_id, "type": "private"}, "message_id": 9,
        "type": {"type": "data"}, "chat_instance": "chat", "data": action,
    }}, None)


async def test_preferences_survive_reload_and_partial_command(tmp_path, monkeypatch):
    async def fetch(symbol):
        return parse_klines(symbol, candles(), NOW)

    monkeypatch.setattr(crypto, "fetch_snapshot", fetch)
    path = tmp_path / "db.json"
    # Existing persisted chat settings predate crypto.
    path.write_text(json.dumps({"version": 46, "chat_settings": [{"chat_id": 17}]}))
    repo = Repository(JsonFileStorage(str(path)))
    await repo.migrate()
    feature = crypto.CryptoFeature()
    feature.repository = repo
    context = MagicMock()
    context.bot.do_api_request = AsyncMock()
    # Enable the capability on the legacy chat, as /settings would.
    repo.chat_settings_for(17).enabled_capabilities.add("chat_meta")
    for action in ("symbol:SOL", "style:candles", "period:30d"):
        await feature.widget_update(widget_query("crypto:" + action), context)
        assert context.bot.do_api_request.call_args.kwargs["api_kwargs"]["data"] == "ok"

    loaded = Repository(JsonFileStorage(str(path)))
    await loaded.migrate()
    assert loaded.chat_settings_for(17).crypto == CryptoPreferences("SOL", "30d", "candles")
    assert loaded.chat_settings_for(99).crypto == CryptoPreferences()
    feature.repository = loaded
    for args, expected_coin in [("", "SOL"), ("ETH", "ETH")]:
        ctx = make_context("crypto", args, chat_id=17, repo=loaded)
        ctx.message.chat.type = "private"
        assert await feature.chat(ctx)
        state = json.loads(ctx.bot.do_api_request.call_args.kwargs["api_kwargs"]["public_data"])
        assert (state["symbol"], state["period"], state["style"]) == (expected_coin, "30d", "candles")


async def test_group_concurrent_controls_merge_and_edit_same_message(monkeypatch, snapshot):
    repo = make_repository()
    feature = crypto.CryptoFeature()
    query = MagicMock()
    query.message.chat.id = -1001
    query.edit_message_media = AsyncMock()
    ctx = MagicMock(repository=repo, callback_query=query, toast=AsyncMock())
    started, release = asyncio.Event(), asyncio.Event()

    async def fetch(symbol):
        started.set()
        await release.wait()
        return snapshot

    monkeypatch.setattr(crypto, "fetch_snapshot", fetch)
    first = asyncio.create_task(feature.pick(ctx, "symbol", "ETH"))
    await started.wait()
    second = asyncio.create_task(feature.pick(ctx, "style", "candles"))
    release.set()
    await asyncio.gather(first, second)
    await feature.pick(ctx, "period", "7d")
    assert repo.chat_settings_for(-1001).crypto == CryptoPreferences("ETH", "7d", "candles")
    assert query.edit_message_media.await_count == 3
    params = query.edit_message_media.call_args.kwargs
    assert "Свечи" in params["media"].caption
    assert "✓ Свечи" in [b.text for row in params["reply_markup"].inline_keyboard for b in row]
    assert render_photo(snapshot, "7d", "candles") != render_photo(snapshot, "7d", "line")


async def test_widget_rejects_bad_choice_disabled_feature_and_outage(monkeypatch):
    feature = crypto.CryptoFeature()
    feature.repository = make_repository()
    context = MagicMock()
    context.bot.do_api_request = AsyncMock()
    fetch = AsyncMock(side_effect=MarketUnavailable)
    monkeypatch.setattr(crypto, "fetch_snapshot", fetch)
    chat = feature.repository.chat_settings_for(17)
    for action in ("crypto:style:renko", "foreign", "crypto:symbol:OTHER"):
        await feature.widget_update(widget_query(action), context)
        assert context.bot.do_api_request.call_args.kwargs["api_kwargs"]["data"] != "ok"
    chat.disabled_features.add("crypto")
    await feature.widget_update(widget_query("crypto:symbol:ETH"), context)
    fetch.assert_not_awaited()
    chat.disabled_features.clear()
    await feature.widget_update(widget_query("crypto:symbol:ETH"), context)
    assert "Binance" in context.bot.do_api_request.call_args.kwargs["api_kwargs"]["data"]
    assert chat.crypto == CryptoPreferences()
