import json
from datetime import datetime
from io import BytesIO
from unittest.mock import AsyncMock, MagicMock

import pytest
from bs4 import BeautifulSoup
from telegram.error import BadRequest
from PIL import Image

from steward.data.models.user import User
from steward.features.admin_stats import AdminStatsFeature, agent_question
from steward.framework.types import from_chat_context
from steward.helpers import admin_agent
from steward.helpers.analytics_chart import ChartReport, render_chart
from steward.helpers.analytics_python import calculate
from steward.helpers.analytics_tables import QueryResult, _windows, query_tables
from steward.helpers.stats_agent import _ZONE
from steward.metrics.base import MetricSample
from tests.conftest import DEFAULT_USER_ID, make_text_context
from tests.telegram_markup import visible_text


NOW = datetime(2026, 12, 8, 15, 30, tzinfo=_ZONE)


def setup():
    ctx = make_text_context("/agent Построй диаграмму участников", chat_id=DEFAULT_USER_ID)
    ctx.bot.do_api_request = AsyncMock()
    ctx.message.reply_text.return_value = AsyncMock()
    ctx.repository.db.admin_ids.add(DEFAULT_USER_ID)
    ctx.repository.db.users = [
        User(1, first_name="Нина"),
        User(2, first_name="Лев"),
        User(3, first_name="Антон"),
    ]

    def sample(name, uid, value):
        return MetricSample({"__name__": name, "user_id": str(uid)}, value)

    ctx.metrics.query = AsyncMock(
        return_value=[
            sample("belarus_rounds_total", 1, 5),
            sample("belarus_solo_rounds_total", 1, 1),
            sample("belarus_rounds_total", 2, 4),
            sample("belarus_rounds_total", 3, 0),
            sample("bot_downloads_total", 1, 3),
            sample("bot_downloads_total", 3, 1),
        ]
    )
    return ctx


def sql_request(sql):
    return {
        "title": "Активность",
        "metrics": ["belarus_rounds_total", "belarus_solo_rounds_total", "bot_downloads_total"],
        "tables": ["users"],
        "start": "2026-12-08",
        "end": "2026-12-08",
        "sql": sql,
    }


async def test_filters_cyrillic_display_names_deduplicates_across_metrics_and_joins():
    ctx = from_chat_context(setup())
    q = sql_request("""
        WITH players AS (
            SELECT DISTINCT user_id FROM metrics WHERE metric LIKE 'belarus%' AND value > 0
        ), downloaders AS (
            SELECT DISTINCT user_id FROM metrics WHERE metric = 'bot_downloads_total' AND value > 0
        )
        SELECT count(*) AS players, count(d.user_id) AS also_downloaded
        FROM players p JOIN users u ON u.id=p.user_id LEFT JOIN downloaders d USING(user_id)
        WHERE instr(lower(u.first_name), 'н') > 0 AND u.is_bot = 0
    """)
    result = await query_tables(ctx, q, NOW)
    assert result.rows == [{"players": 1, "also_downloaded": 1}]
    expr = ctx.metrics.query.await_args.args[0]
    assert 'job="bot"' in expr and "increase(" in expr and "[55800s]" in expr
    assert ctx.metrics.query.await_args.kwargs == {"strict": True}


async def test_unrelated_future_metric_gauge_and_missing_intervals():
    ctx = from_chat_context(setup())
    ctx.metrics.query.side_effect = [[], [MetricSample({"__name__": "new_queue_depth"}, 3)]]
    q = {
        "title": "Очередь",
        "metrics": ["new_queue_depth"],
        "start": "2026-12-07",
        "end": "2026-12-08",
        "bucket": "day",
        "sql": "SELECT p.period, m.value FROM periods p LEFT JOIN metrics m USING(period) ORDER BY 1",
    }
    result = await query_tables(ctx, q, NOW)
    assert result.rows == [{"period": "2026-12-07", "value": None}, {"period": "2026-12-08", "value": 3}]
    assert "last_over_time" in ctx.metrics.query.await_args.args[0]


@pytest.mark.parametrize(
    "sql",
    [
        "DELETE FROM users",
        "UPDATE users SET monkeys=0",
        "CREATE TABLE another(a)",
        "ATTACH DATABASE ':memory:' AS other",
        "PRAGMA table_list",
        "SELECT stand_description FROM users",
        "SELECT id FROM users; DELETE FROM users",
    ],
)
async def test_read_only_snapshot(sql):
    ctx = from_chat_context(setup())
    with pytest.raises(ValueError):
        await query_tables(ctx, {"title": "Запрос", "tables": ["users"], "sql": sql}, NOW)
    assert [u.id for u in ctx.repository.db.users] == [1, 2, 3]


async def test_result_limit_and_empty_metrics():
    ctx = from_chat_context(setup())
    ctx.repository.db.users = [User(i) for i in range(501)]
    with pytest.raises(ValueError, match="500"):
        await query_tables(
            ctx, {"title": "Рейтинг", "tables": ["users"], "sql": "SELECT id FROM users"}, NOW
        )
    ctx.metrics.query.return_value = []
    q = sql_request("SELECT count(*) AS n FROM metrics")
    q.pop("tables")
    result = await query_tables(ctx, q, NOW)
    assert not result.rows and "Нет наблюдений" in result.context


def test_activity_report_formats_counts_and_escapes_literals():
    result = QueryResult("Действия @vmt1n", "01.01.2026 — 10.12.2026 по Минску", ["действие", "количество"], [
        {"действие": "Сообщения", "количество": 123671.0},
        {"действие": "Ответы: <Беларусь> & игры", "количество": 9.0},
    ])
    report = result.render_html()
    assert "<b>123\u202f671</b>" in report
    assert visible_text(report, "HTML").splitlines() == [
        result.title, result.context, "", "Сообщения — 123\u202f671", "Ответы: <Беларусь> & игры — 9",
    ]

    native = BeautifulSoup(result.rich_table(collapsible=False), "html.parser")
    assert native.table.has_attr("striped") and native.table.has_attr("compact")
    assert [cell.text for cell in native.select("th")] == result.columns
    assert [cell.text for cell in native.select('td[align="right"]')] == ["123\u202f671", "9"]
    assert native.select("tr")[-1].td.text == "Ответы: <Беларусь> & игры"


def test_table_preserves_fields_and_truncates_at_complete_rows():
    row = {"user_id": 123456, "доля, %": 12.375, "<имя>": "🃏" * 100, "очки": None}
    result = QueryResult("<Игроки>", "А & Б", list(row), [row] * 100)
    text = visible_text(result.render_html(), "HTML")
    assert text.startswith("<Игроки>\nА & Б\n\nuser_id — 123456\nдоля, % — 12,375\n<имя> — 🃏")
    shown = text.count("очки — нет данных")
    assert 0 < shown < 100 and text.endswith(f"Показано строк: {shown} из 100")
    assert len(text.encode("utf-16-le")) // 2 < 4096

    native = BeautifulSoup(result.rich_table(collapsible=False), "html.parser")
    assert len(native.table.select("tr")) == 9
    assert native.details.summary.text == "Ещё строк: 92"
    assert len(native.details.select("td")) == 92 * len(row)


def test_bins_cover_partial_weeks_and_months():
    assert [
        p for p, _ in _windows({"start": "2026-11-29", "end": "2026-12-08", "bucket": "week"}, NOW)
    ] == ["2026-11-29", "2026-11-30", "2026-12-07"]
    assert [
        p for p, _ in _windows({"start": "2026-11-29", "end": "2026-12-08", "bucket": "month"}, NOW)
    ] == ["2026-11-29", "2026-12-01"]


@pytest.mark.parametrize("kind", ["line", "area", "bar", "barh", "scatter", "pie", "donut"])
def test_branded_png_types(kind):
    data = QueryResult(
        "Раунды по режимам", "Тестовые данные", ["x", "y"], [{"x": "Дуэли", "y": 3}, {"x": "Соло", "y": 6}]
    )
    image = Image.open(BytesIO(render_chart(data, {"type": kind, "x": "x", "y": "y", "unit": "Раунды"})))
    assert image.format == "PNG" and image.width > 1000
    assert image.getpixel((0, 0))[:3] == (248, 246, 239)


def test_scatter_allows_repeated_x_but_pie_rejects_negative_values():
    data = QueryResult("Выборка", "Источник", ["x", "y"], [{"x": 1, "y": 1}, {"x": 1, "y": 3}])
    assert render_chart(data, {"type": "scatter", "x": "x", "y": "y"}).startswith(b"\x89PNG")
    data.rows[1] = {"x": 2, "y": -1}
    with pytest.raises(ValueError, match="неотрицательные"):
        render_chart(data, {"type": "pie", "x": "x", "y": "y"})


async def test_chart_entry_delivery_followup_and_auth(monkeypatch):
    ctx = setup()
    sql = "SELECT first_name AS имя, monkeys AS баланс FROM users ORDER BY id"
    transform = "return [{'имя': r['имя'], 'всего': r['баланс'] * 2} for r in rows]"
    plan = [
        {"tool": "query", "tables": ["users"], "title": "Баланс участников", "sql": sql},
        {"tool": "python", "label": "Двойной баланс", "code": transform, "output": "table"},
        {"tool": "report", "chart": {"type": "donut", "x": "имя", "y": "всего"}},
    ]
    llm = AsyncMock(side_effect=[json.dumps(p) for p in plan])
    monkeypatch.setattr(admin_agent, "make_text_query", llm)
    monkeypatch.setattr("steward.features.admin_stats.check_limit", lambda *args: True)
    assert await AdminStatsFeature().chat(ctx)
    ctx.message.reply_text.return_value.delete.assert_awaited_once()
    params = ctx.bot.do_api_request.await_args.kwargs["api_kwargs"]
    rich = params["rich_message"]
    html = BeautifulSoup(rich["html"], "html.parser")
    assert html.h2.string == "Двойной баланс" and html.details.table.find(string="200")
    assert html.img["src"] == "tg://photo?id=" + rich["media"][0]["id"]
    key = rich["media"][0]["media"]["media"].removeprefix("attach://")
    assert params[key].input_file_content.startswith(b"\x89PNG")
    ctx.bot.id = 12
    ctx.message.reply_to_message = MagicMock(chat=ctx.message.chat, text=None, caption=None)
    ctx.message.reply_to_message.to_dict.return_value = {"rich_message": {"blocks": [
        {"type": "paragraph", "text": "Статистика Дворецкого"},
        {"type": "heading", "text": "Двойной баланс"},
        {"type": "details", "blocks": [{"type": "table", "cells": [
            [{"text": "Нина"}, {"text": {"type": "bold", "text": "200"}}],
        ]}]},
    ]}}
    ctx.message.reply_to_message.from_user.id = 12
    ctx.message.text = "А теперь линиями?"
    assert "Двойной баланс\nНина · 200" in agent_question(ctx.message, ctx.bot)
    ctx.repository.db.admin_ids.clear()
    assert await AdminStatsFeature().chat(ctx)
    assert llm.await_count == 3
    ctx.bot.do_api_request.assert_awaited_once()


async def test_transform_rejects_nested_results_and_variable_schema():
    for code in ("return [{'x':[1]}]", "return [{'x':1},{'y':2}]"):
        with pytest.raises(ValueError):
            await calculate(code, [], table=True)


async def test_named_results_join_across_independent_windows(monkeypatch):
    ctx = setup()
    ctx.metrics.query.side_effect = [
        [
            MetricSample({"__name__": "belarus_rounds_total", "user_id": "1"}, 3),
            MetricSample({"__name__": "belarus_rounds_total", "user_id": "2"}, 4),
        ],
        [MetricSample({"__name__": "bot_downloads_total", "user_id": "2"}, 1)],
    ]
    collect = {
        "tool": "query",
        "title": "Участники",
        "sql": "SELECT DISTINCT user_id FROM metrics WHERE value>0",
    }
    from datetime import timedelta

    day = datetime.now(_ZONE).date()
    yesterday = str(day - timedelta(days=1))
    actions = [
        dict(
            collect, start=yesterday, end=yesterday, metrics=["belarus_rounds_total"], save_as="r_players"
        ),
        dict(
            collect, start=str(day), end=str(day), metrics=["bot_downloads_total"], save_as="r_downloaders"
        ),
        {
            "tool": "query",
            "title": "Пересечение",
            "tables": ["r_players", "r_downloaders", "users"],
            "sql": "SELECT first_name FROM r_players JOIN r_downloaders USING(user_id) JOIN users ON id=user_id",
        },
        {"tool": "report"},
    ]
    monkeypatch.setattr(
        admin_agent, "make_text_query", AsyncMock(side_effect=[json.dumps(a) for a in actions])
    )
    monkeypatch.setattr("steward.features.admin_stats.check_limit", lambda *args: True)
    assert await AdminStatsFeature().chat(ctx)
    assert "Лев" in ctx.bot.do_api_request.await_args.kwargs["api_kwargs"]["rich_message"]["html"]
    assert ctx.metrics.query.await_count == 2


async def test_chart_rejected_by_telegram_still_delivers_report_in_chat(monkeypatch):

    ctx = setup()
    prepared = ChartReport("Участники\nТестовые данные\nлюди\n3", b"test")
    monkeypatch.setattr(
        "steward.features.admin_stats.answer_stats_question", AsyncMock(return_value=prepared)
    )
    monkeypatch.setattr("steward.features.admin_stats.check_limit", lambda *args: True)
    ctx.message.reply_photo.side_effect = BadRequest("Photo rejected")
    assert await AdminStatsFeature().chat(ctx)
    assert prepared.text in ctx.message.reply_text.return_value.edit_text.await_args.args[0]


async def test_long_chart_caption_and_full_message_are_valid_html(monkeypatch):
    ctx = setup()
    result = QueryResult("Действия <&>", "Источник", ["действие", "количество"], [
        {"действие": "🂡" * 60, "количество": i} for i in range(20)
    ])
    monkeypatch.setattr("steward.features.admin_stats.answer_stats_question",
                        AsyncMock(return_value=ChartReport(result.render_html(), b"png")))
    monkeypatch.setattr("steward.features.admin_stats.check_limit", lambda *args: True)
    assert await AdminStatsFeature().chat(ctx)
    attachment = ctx.message.reply_photo.await_args.kwargs
    caption = visible_text(attachment["caption"], attachment["parse_mode"])
    assert caption == "Статистика Дворецкого\n\nДействия <&>\nИсточник"
    edit = ctx.message.reply_text.return_value.edit_text.await_args
    text = visible_text(edit.args[0], edit.kwargs["parse_mode"])
    assert text.startswith(caption) and text.endswith(" — 19")


async def test_native_table_rejected_falls_back_to_formatted_report(monkeypatch):
    ctx = setup()
    ctx.bot.do_api_request.side_effect = BadRequest("unsupported")
    plan = [{"tool": "query", "tables": ["users"], "title": "Участники",
             "sql": "SELECT first_name FROM users"}, {"tool": "report"}]
    monkeypatch.setattr(admin_agent, "make_text_query", AsyncMock(side_effect=[json.dumps(p) for p in plan]))
    monkeypatch.setattr("steward.features.admin_stats.check_limit", lambda *args: True)
    assert await AdminStatsFeature().chat(ctx)
    edit = ctx.message.reply_text.return_value.edit_text.await_args
    assert "Нина" in visible_text(edit.args[0], edit.kwargs["parse_mode"])
    ctx.message.reply_text.return_value.delete.assert_not_awaited()
