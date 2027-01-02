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
from steward.framework import CommandInput, MessageContent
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
    monkeypatch.setattr(crypto, "catalog", AsyncMock(return_value={"pairs": {}, "names": {}}))
    await feature.show(ctx, CommandInput(MessageContent(ctx.message, "OTHER")), symbol="OTHER")
    fetch.assert_not_awaited()
    assert "/crypto ETH 7d" in ctx.reply.call_args.args[0]
    await feature.show(ctx, CommandInput(MessageContent(ctx.message, "")))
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
    await crypto.CryptoFeature().show(ctx, CommandInput(MessageContent(ctx.message, "ton")), symbol="ton")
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


def test_full_comparison_payload():
    from steward.features.crypto.card import chart_widget_state
    from steward.features.crypto.market import COINS, Snapshot, comparison_scale

    base = parse_klines("BTC", candles(), NOW)
    alt = candles()
    for row in alt:
        row[1:] = [v / 1000 for v in row[1:]]
    other = parse_klines("ETH", alt, NOW)
    combined = Snapshot("BTC", NOW, base.series, {k: other.series["30d"] for k in COINS if k != "BTC"})
    state = chart_widget_state(combined, "30d", "candles")
    assert max(len(v.encode()) for v in state.values()) <= 1024
    meta = json.loads(state["public_data"])
    assert len(meta["lines"]) == 6 and meta["n"] == 30
    wire = b64decode(state["chat_data"] + meta["tail"])
    assert len(wire) == 30 * 32 + 6 * 31
    _, _, lines = comparison_scale(combined, "30d")
    assert lines["ETH"] == pytest.approx(base.series["30d"].prices)
    assert "DOGE" in caption(combined, "30d")
    assert render_photo(combined, "30d", "candles").startswith(b"\x89PNG")


async def test_custom_range_paginates_and_preserves_partial_last_bar(monkeypatch):
    from steward.features.crypto import market

    requests = []
    start = market._midnight("2020-01-01")
    end = start + 1012 * 86400
    async def request(params):
        requests.append(params)
        assert params["endTime"] == end * 1000 - 1
        return [[params["startTime"] + i * 86400000, 2, 4, 1, 3] for i in range(params["limit"])]
    monkeypatch.setattr(market, "_request_klines", request)
    series = await market.fetch_window("XRP", start, end, "1d", 86400)
    assert [r["limit"] for r in requests] == [1000, 12]
    assert requests[1]["startTime"] == (start + 1000 * 86400) * 1000
    assert len(series.bars) == 30 and series.bars[-1] == (2, 4, 1, 3)
    assert series.step == 34 * 86400


@pytest.mark.parametrize("a,b", [("31.02.2025", "01.03.2025"), ("2025-03-31", "2025-03-01"),
                                 ("2025-01-01", "9999-12-31")])
def test_bad_dates(a, b):
    with pytest.raises(ValueError):
        crypto.date_range(a, b)


async def test_range_input_targets_original_and_survives_reload(tmp_path, monkeypatch):
    from steward.features.crypto.market import Snapshot
    from tests.conftest import make_text_context

    repo = Repository(JsonFileStorage(str(tmp_path / "settings.json")))
    await repo.migrate()
    feature = crypto.CryptoFeature()
    feature.repository = repo
    context = MagicMock()
    context.bot.do_api_request = AsyncMock()
    context.bot.send_message = AsyncMock(return_value=MagicMock(message_id=455))
    snapshot = parse_klines("BTC", candles(), NOW)
    async def fetch(choice):
        return Snapshot(choice.symbol, NOW, {choice.period: snapshot.series["7d"]},
                        {s: snapshot.series["7d"] for s in choice.comparisons})
    monkeypatch.setattr(crypto, "fetch_selected", fetch)
    await feature.widget_update(widget_query("chart:add:ETH"), context)
    await feature.widget_update(widget_query("chart:add:SOL"), context)
    await feature.widget_update(widget_query("chart:dates:ask"), context)
    assert context.bot.send_message.call_args.kwargs["reply_parameters"].message_id == 9
    for user in [21, 17]:
        ctx = make_text_context("01.03.2025 31.03.2025", repo=repo, chat_id=17, user_id=user)
        ctx.bot = context.bot
        ctx.message.reply_to_message = MagicMock(message_id=455)
        assert await feature.chat(ctx) == (user == 17)
    assert ctx.bot.do_api_request.call_args.kwargs["api_kwargs"]["message_id"] == 9
    loaded = Repository(JsonFileStorage(str(tmp_path / "settings.json")))
    await loaded.migrate()
    prefs = loaded.chat_settings_for(17).crypto
    assert prefs.comparisons == ["ETH", "SOL"]
    assert (prefs.period, prefs.date_from, prefs.date_to) == ("custom", "2025-03-01", "2025-03-31")
    cmd = make_context("crypto", "range 2025-02-01 2025-02-28", repo=loaded, chat_id=17)
    cmd.message.chat.type = "private"
    assert await feature.chat(cmd)
    assert loaded.chat_settings_for(17).crypto.date_to == "2025-02-28"


async def test_comparison_group_add_remove_and_missing_history(monkeypatch):
    from steward.features.crypto.market import Snapshot

    repo = make_repository()
    ctx = MagicMock(repository=repo, toast=AsyncMock())
    ctx.callback_query.message.chat.id = -100
    ctx.callback_query.edit_message_media = AsyncMock()
    feature = crypto.CryptoFeature()
    snapshot = parse_klines("BTC", candles(), NOW)
    async def fetch(choice):
        if "SOL" in choice.comparisons:
            raise MarketUnavailable("Нет данных")
        return Snapshot(choice.symbol, NOW, snapshot.series,
                        {s: snapshot.series[choice.period] for s in choice.comparisons})
    monkeypatch.setattr(crypto, "fetch_selected", fetch)
    monkeypatch.setattr(crypto, "fetch_snapshot", AsyncMock(return_value=snapshot))
    await feature.pick(ctx, "add", "ETH")
    await feature.pick(ctx, "add", "ETH")
    await feature.pick(ctx, "add", "SOL")
    assert repo.chat_settings_for(-100).crypto.comparisons == ["ETH"]
    ctx.toast.assert_awaited_with("Нет данных", alert=True)
    await feature.pick(ctx, "remove", "ETH")
    assert repo.chat_settings_for(-100).crypto.comparisons == []


async def test_group_date_prompt_retries_and_edits_photo(monkeypatch, snapshot):
    from steward.features.crypto.market import Snapshot
    from tests.conftest import make_text_context

    feature = crypto.CryptoFeature()
    repo = feature.repository = make_repository()
    ctx = MagicMock(user_id=25, repository=repo, toast=AsyncMock())
    ctx.callback_query.message.chat.id = -100
    ctx.callback_query.message.message_id = 83
    ctx.callback_query.message.is_topic_message = True
    ctx.callback_query.message.message_thread_id = 6
    ctx.bot.send_message = AsyncMock(side_effect=[MagicMock(message_id=91), MagicMock(message_id=92)])
    ctx.bot.edit_message_media = AsyncMock()
    await feature.pick(ctx, "dates", "ask")
    assert ctx.bot.send_message.call_args.kwargs["message_thread_id"] == 6

    monkeypatch.setattr(crypto, "fetch_selected", AsyncMock(return_value=Snapshot(
        "BTC", snapshot.at, {"custom": snapshot.series["7d"]})))
    for prompt_id, text in [(91, "31.03.2025 30.03.2025"), (92, "31.03.2025 31.03.2025")]:
        reply = make_text_context(text, repo=repo, chat_id=-100, user_id=25)
        reply.bot = ctx.bot
        reply.message.reply_to_message = MagicMock(message_id=prompt_id)
        assert await feature.chat(reply)
    assert ctx.bot.send_message.await_count == 2
    params = ctx.bot.edit_message_media.call_args.kwargs
    assert (params["chat_id"], params["message_id"]) == (-100, 83)
    assert repo.chat_settings_for(-100).crypto.date_to == "2025-03-31"


async def test_market_catalog_search_and_alternative_quote(monkeypatch, snapshot):
    from steward.features.crypto import market
    from steward.features.crypto.catalog import build_catalog

    def pair(base, quote, status="TRADING"):
        return dict(baseAsset=base, quoteAsset=quote, symbol=base+quote,
                    status=status, isSpotTradingAllowed=True)
    markets = build_catalog([pair("ADA", "BTC"), pair("ADA", "USDT"), pair("ADA", "EUR", "BREAK")],
                            [{"assetCode": "ADA", "assetName": "Cardano"}])
    assert markets == {"pairs": {"ADA": ["BTC", "USDT"]}, "names": {"ADA": "Cardano", "BTC": "Bitcoin", "USDT": "USDT"}}
    fetch = AsyncMock(return_value=snapshot.series["1d"])
    monkeypatch.setattr(market, "fetch_window", fetch)
    monkeypatch.setattr(crypto, "catalog", AsyncMock(return_value=markets))
    ctx = make_context("crypto", "ADA/BTC", chat_id=17)
    ctx.bot.username = "test_bot"
    ctx.message.chat.type = "private"
    ctx.bot.do_api_request = AsyncMock(return_value={"message_id": 221})
    feature = crypto.CryptoFeature()
    assert await feature.chat(ctx)
    assert fetch.call_args.args[0] == "ADA" and fetch.call_args.args[-1] == "BTC"
    params = ctx.bot.do_api_request.call_args.kwargs["api_kwargs"]
    state = json.loads(params["public_data"])
    assert (state["name"], state["quote"]) == ("Cardano", "BTC")
    settings = ctx.repository.chat_settings_for(17)
    assert settings.crypto.quote == "BTC"
    assert "startapp=cr_17_" + settings.crypto_cards["221"] in params["html"]
    assert len(zlib.compress(params["html"].encode(), 9)) <= 4096


@pytest.mark.parametrize("kind", ["w", "p"])
async def test_search_updates_original_chart_and_persists(tmp_path, monkeypatch, snapshot, kind):
    from dataclasses import replace
    from aiohttp import web
    from steward.features.crypto import http as crypto_routes
    from steward.features.crypto import market

    repo = Repository(JsonFileStorage(str(tmp_path / "db.json")))
    await repo.migrate()
    feature = crypto.CryptoFeature()
    feature.repository = repo
    token = kind + "f" * 24
    settings = repo.chat_settings_for(17)
    settings.crypto_cards["88"] = token
    markets = {"names": {"BTC": "Bitcoin", "USDC": "USD Coin", "ADA": "Cardano"},
               "pairs": {"BTC": ["USDC"], "ADA": ["USDT"]}}
    lookup = AsyncMock(return_value=markets)
    monkeypatch.setattr(crypto_routes, "catalog", lookup)
    monkeypatch.setattr(crypto, "catalog", lookup)
    monkeypatch.setattr(crypto_routes, "require_user", lambda req: 17)
    monkeypatch.setattr(market, "fetch_window", AsyncMock(return_value=snapshot.series["1d"]))
    bot = MagicMock(username="cryptobot", do_api_request=AsyncMock(), edit_message_media=AsyncMock())
    request = MagicMock(app={"bot": bot, "handlers": [feature], "repository": repo},
                        match_info={"chat": "17", "card": token}, method="GET")
    assert json.loads((await crypto_routes.chart_search(request)).body)["choice"]["quote"] == "USDT"
    request.method = "POST"
    request.json = AsyncMock(return_value={"field": "quote", "value": "USDC"})
    assert (await crypto_routes.chart_search(request)).status == 200
    if kind == "w":
        args = bot.do_api_request.call_args.kwargs["api_kwargs"]
        assert json.loads(args["public_data"])["quote"] == "USDC"
    else:
        args = bot.edit_message_media.call_args.kwargs
        assert "BTC/USDC" in args["media"].caption
        assert token in args["reply_markup"].inline_keyboard[0][1].url
    assert (args["chat_id"], args["message_id"]) == (17, 88)
    loaded = Repository(JsonFileStorage(str(tmp_path / "db.json")))
    await loaded.migrate()
    assert loaded.chat_settings_for(17).crypto == replace(CryptoPreferences(), quote="USDC")
    assert loaded.chat_settings_for(17).crypto_cards["88"] == token
    request.json.return_value = {"field": "add", "value": "ADA"}
    assert (await crypto_routes.chart_search(request)).status == 422
    assert settings.crypto.comparisons == []
    request.json.return_value = {"field": "pair", "value": "ADA/USDT"}
    assert (await crypto_routes.chart_search(request)).status == 200
    assert (settings.crypto.symbol, settings.crypto.quote) == ("ADA", "USDT")
    request.match_info["chat"] = "18"
    with pytest.raises(web.HTTPForbidden):
        await crypto_routes.chart_search(request)
    request.match_info = {"chat": "17", "card": "invalid"}
    with pytest.raises(web.HTTPNotFound):
        await crypto_routes.chart_search(request)


async def test_group_search_requires_current_member_and_registered_target(monkeypatch):
    from aiohttp import web
    from steward.features.crypto import http as crypto_routes

    repo = make_repository()
    token = "p" + "0" * 24
    settings = repo.chat_settings_for(-123)
    settings.enabled_capabilities.add("chat_meta")
    settings.crypto_cards["42"] = token
    member = MagicMock(status="left", is_member=False)
    bot = MagicMock(get_chat_member=AsyncMock(return_value=member))
    request = MagicMock(app={"bot": bot, "repository": repo}, method="GET",
                        match_info={"chat": "-123", "card": token})
    monkeypatch.setattr(crypto_routes, "require_user", lambda req: 44)
    monkeypatch.setattr(crypto_routes, "catalog", AsyncMock(return_value={"pairs": {}, "names": {}}))
    with pytest.raises(web.HTTPForbidden):
        await crypto_routes.chart_search(request)
    member.status = "member"
    assert (await crypto_routes.chart_search(request)).status == 200
    request.match_info["card"] = "w" + "0" * 24
    with pytest.raises(web.HTTPNotFound):
        await crypto_routes.chart_search(request)
