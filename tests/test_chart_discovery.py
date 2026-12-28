"""Offline Telegram requests, including real metric selectors, chart choice and rendering."""
import json
from datetime import datetime, timedelta, timezone
from io import BytesIO
from unittest.mock import AsyncMock

import pytest
from PIL import Image

from steward.features._special import ai_router
from steward.features.registry import application_handlers
from steward.features.stats import StatsFeature, suggest
from steward.framework.types import from_chat_context
from steward.helpers import ai, openai_provider
from steward.metrics.base import MetricSample, MetricSeries
from tests.conftest import CHAT_ID, DEFAULT_USER_ID, get_reply_text, make_text_context
from tests.test_ai_model import completion, function_call, mock_responses, streamed


def request(monkeypatch, text="Дворецкий, сделай какой-то крутой график", chat=CHAT_ID):
    ctx = make_text_context(text, chat_id=chat)
    ctx.bot.id = 1
    ctx.bot.username = "testbot"
    ctx.message.id = 50
    ctx.message.date = datetime(2026, 12, 28, 12, tzinfo=timezone.utc)
    ctx.message.reply_photo.return_value.id = 51
    ctx.repository.chat_settings_for(chat).enabled_capabilities.update({"ai", "stats"})
    ctx.client = None
    ctx.metrics.query = AsyncMock(return_value=[])
    ctx.metrics.query_range = AsyncMock(return_value=[])
    handlers = application_handlers(None)
    for h in handlers:
        h.repository = ctx.repository
    monkeypatch.setattr(ai_router, "check_limit", lambda *a, **kw: None)
    monkeypatch.setattr(ai, "_ai_settings", ctx.repository.db)
    monkeypatch.setattr(ai, "configured_keys", lambda: ("test",))
    monkeypatch.setattr(openai_provider, "configured_keys", lambda: ("test",))
    monkeypatch.setattr(openai_provider, "check_limit", lambda *a, **kw: None)
    return ctx, handlers[-2]


def series(query, start, end, step, *, strict):
    assert strict
    if "bot_messages_total" not in query:
        return []
    peak = 5 if 'action_type="chat"' in query else 8
    return [MetricSeries({}, [(t, 97 if i == peak else i) for i, t in enumerate(range(start, end + 1, step))])]


@pytest.mark.parametrize("pick", ["compare", "calendar", "text", "offline"])
async def test_open_chart_explores_before_choosing_and_always_sends_one_photo(monkeypatch, pick):
    ctx, router = request(monkeypatch)
    ctx.metrics.query_range.side_effect = series
    requests = []

    def respond(request):
        body = json.loads(request.content)
        requests.append(body)
        choices = json.loads(body["input"][0]["content"])
        ids = {c["metric"]: c["id"] for c in choices["candidates"]}
        if pick == "text":
            return completion("Ты использовал 2 инструмента")
        if pick == "offline":
            raise TimeoutError()
        return function_call("plot", {
            "primary": ids["messages"], "secondary": ids["reactions"] if pick == "compare" else None,
            "style": pick,
        })

    mock_responses(monkeypatch, respond)
    assert await router.chat(ctx)
    body, = requests
    assert body["model"] == "gpt-6.3-astra" and body["reasoning"] == {"effort": "high"}
    assert body["tool_choice"] == "required" and [tool["name"] for tool in body["tools"]] == ["plot"]
    assert "bot_handler_calls_total" not in str(body) and str(CHAT_ID) not in str(body)
    assert all(f'chat_id="{CHAT_ID}"' in call.args[0] for call in ctx.metrics.query_range.await_args_list)
    assert ctx.metrics.query_range.await_count == 5
    ctx.message.reply_text.assert_not_awaited()
    ctx.message.reply_photo.assert_awaited_once()
    photo = ctx.message.reply_photo.await_args.kwargs
    assert "97" in photo["caption"] and "инструмент" not in photo["caption"]
    assert ("Реакции" in photo["caption"]) == (pick != "calendar")
    image = Image.open(BytesIO(photo["photo"]))
    assert image.format == "PNG" and image.width == 1200
    assert ctx.repository.db.ai_messages[f"{CHAT_ID}_51"].explicit_dialogue


async def test_agent_can_explore_chosen_period_in_dm_and_only_render_observed_sources(monkeypatch):
    ctx, router = request(monkeypatch, "Выбери сам, что визуализировать за неделю", DEFAULT_USER_ID)
    requests = []

    async def totals(query, *, strict):
        if "sum by (download_type)" in query:
            return [MetricSample({"download_type": name}, n) for name, n in (("tiktok", 9), ("reels", 7))]
        return []

    ctx.metrics.query.side_effect = totals

    def respond(request):
        body = json.loads(request.content)
        requests.append(body)
        if len(requests) == 1:
            return streamed(function_call("discover_chart", {"scope": None, "period": "7d"}))
        data = json.loads(body["input"][0]["content"])
        return function_call("plot", {"primary": data["candidates"][0]["id"], "secondary": None, "style": "donut"})

    mock_responses(monkeypatch, respond)
    assert await router.chat(ctx)
    plan, choose = requests
    assert "discover_chart" in [tool["name"] for tool in plan["tools"]]
    assert "TikTok" in str(choose["input"]) and "Instagram" in str(choose["input"])
    assert "Выбери сам" not in str(choose["input"])
    assert all(f'user_id="{DEFAULT_USER_ID}"' in call.args[0] for call in ctx.metrics.query.await_args_list)
    assert "Скачивания по источникам" in ctx.message.reply_photo.await_args.kwargs["caption"]
    ctx.metrics.inc.assert_any_call("bot_ai_chart_total", {"scope": "me", "result": "donut"})


@pytest.mark.parametrize("mode", ["disabled", "empty", "revoked"])
async def test_discovery_cannot_publish_revoked_or_missing_data(monkeypatch, mode):
    ctx, router = request(monkeypatch)
    settings = ctx.repository.chat_settings_for(CHAT_ID)
    if mode == "disabled":
        settings.disabled_features.add("stats")
    if mode == "revoked":
        async def revoke(*args, **kwargs):
            settings.disabled_features.add("stats")
            return series(*args, **kwargs)
        ctx.metrics.query_range.side_effect = revoke
    choose = AsyncMock()
    monkeypatch.setattr(suggest, "_select", choose)
    assert await router.chat(ctx)
    choose.assert_not_awaited()
    ctx.message.reply_photo.assert_not_awaited()
    if mode == "disabled":
        ctx.metrics.query.assert_not_awaited()
    expected = {"disabled": "недоступна", "empty": "нет наблюдений", "revoked": "Доступ"}
    assert expected[mode] in get_reply_text(ctx.message.reply_text)


async def test_calendar_keeps_gaps_and_does_not_replace_them_with_zero(monkeypatch):
    ctx, _ = request(monkeypatch)
    now = ctx.message.date.replace(hour=0)
    ctx.metrics.query_range.return_value = [MetricSeries({}, [
        (now.timestamp(), 0), ((now - timedelta(days=3)).timestamp(), 101),
    ])]
    report = await StatsFeature().activity(from_chat_context(ctx), "chat", "30d", metric="messages", chart="calendar")
    assert report.png.startswith(b"\x89PNG")
    assert "2026-12-27   0" in report.fallback and "2026-12-26   —" in report.fallback
    assert "101" in report.text
