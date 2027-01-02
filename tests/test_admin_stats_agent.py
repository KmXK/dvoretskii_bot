import asyncio
import json
from datetime import datetime
from unittest.mock import AsyncMock, MagicMock

import pytest
from bs4 import BeautifulSoup
from telegram.error import BadRequest

from steward.bot.bot import Bot
from steward.data.models.belarus import BelarusAttempt, BelarusDay, BelarusGuess, BelarusLocation
from steward.data.models.chat import Chat
from steward.data.models.user import User
from steward.features._special.ai_router import AiRouterHandler
from steward.features.admin_stats import AdminStatsFeature, agent_question
from steward.helpers.analytics_python import calculate
from steward.framework.types import from_chat_context
from steward.helpers import admin_agent, ai
from steward.helpers.stats_agent import _measure, _window, _ZONE, answer_stats_question
from steward.metrics.base import MetricQueryError, MetricSample
from tests.conftest import CHAT_ID, DEFAULT_USER_ID, get_reply_text, make_context
from tests.telegram_markup import visible_text


@pytest.fixture(autouse=True)
def reset_agent_limit(monkeypatch):
    monkeypatch.setattr("steward.features.admin_stats.check_limit", lambda *args: True)


def stats_context(admin=True, chat_id=DEFAULT_USER_ID):
    ctx = make_context("agent", "сколько уникальных пользователей пользовались ботом?", chat_id=chat_id)
    ctx.message.reply_text.return_value = AsyncMock()
    ctx.bot.do_api_request = AsyncMock()
    ctx.bot.username = "testbot"
    ctx.bot.send_message = AsyncMock()
    ctx.metrics.query = AsyncMock(return_value=[MetricSample({}, 7)])
    if admin:
        ctx.repository.db.admin_ids.add(DEFAULT_USER_ID)
    return ctx


def rendered_reply(method):
    assert method.await_args.kwargs["parse_mode"] == "HTML"
    return visible_text(get_reply_text(method), "HTML")


def model(monkeypatch, *responses):
    query = AsyncMock(side_effect=responses)
    monkeypatch.setattr(admin_agent, "make_text_query", query)
    return query


def router(monkeypatch, ctx):
    monkeypatch.setattr("steward.features._special.ai_router.make_text_query", AsyncMock(return_value='{"tool":"analytics"}'))
    monkeypatch.setattr("steward.features._special.ai_router.check_limit", lambda *a, **kw: True)
    handler = AiRouterHandler([])
    handler.repository = ctx.repository
    return handler


MEASURE = '{"tool":"measure","queries":[{"metric":"unique_users"}]}'
REPORT = '{"tool":"report"}'


BELARUS_QUESTION = 'сколько людей за сегодня сыграли в игру "Беларусь дня" и кто это был'


@pytest.mark.parametrize(("chat_id", "chat_type"), [
    (DEFAULT_USER_ID, "private"), (-42, "group"), (CHAT_ID, "supergroup"),
])
async def test_player_question_reaches_agent_only_in_private(monkeypatch, chat_id, chat_type):
    ctx = stats_context(chat_id=chat_id)
    ctx.message.text = "/agent " + BELARUS_QUESTION
    ctx.message.chat.type = chat_type
    ctx.update.effective_chat = ctx.message.chat
    if chat_type == "supergroup":
        ctx.message.is_topic_message = True
        ctx.message.message_thread_id = 42
    ctx.repository.chat_settings_for(chat_id).enabled_capabilities.clear()
    today = datetime.now(_ZONE).date().isoformat()
    ctx.repository.db.users = [User(101, first_name="Лев")]
    ctx.repository.db.belarus_days[today] = BelarusDay(
        [BelarusLocation(53, 27, "Минск", "Минская", "")],
        {"101": BelarusAttempt([BelarusGuess(53, 27, 0, 100)])},
    )
    plan = model(monkeypatch, json.dumps({
        "tool": "query", "tables": ["belarus_daily_guesses", "users"],
        "title": "Игроки сегодня",
        "sql": ("SELECT COUNT(DISTINCT user_id) AS количество, GROUP_CONCAT(DISTINCT first_name) AS игроки "
                f"FROM belarus_daily_guesses JOIN users ON users.id = user_id WHERE day = '{today}'"),
    }), REPORT)
    classify = AsyncMock(return_value='{"tool":"chat"}')
    monkeypatch.setattr("steward.features._special.ai_router.make_text_query", classify)
    monkeypatch.setattr("steward.features.routing.has_active_session_in_chat", lambda _: chat_id < 0)

    bot = Bot([AdminStatsFeature(), AiRouterHandler([])], ctx.repository, MagicMock())
    await bot._dispatch_action(ctx, "chat", None)

    if chat_type != "private":
        plan.assert_not_awaited()
        classify.assert_not_awaited()
        ctx.bot.do_api_request.assert_not_awaited()
        assert "личке" in get_reply_text(ctx.message.reply_text)
        return
    assert plan.await_args_list[0].args[2][0] == ("user", BELARUS_QUESTION)
    sent = ctx.bot.do_api_request.await_args
    assert sent.args == ("sendRichMessage",)
    params = sent.kwargs["api_kwargs"]
    assert params["chat_id"] == chat_id and params["reply_parameters"]["message_id"] == ctx.message.message_id
    html = BeautifulSoup(params["rich_message"]["html"], "html.parser")
    assert html.h2.string == "Игроки сегодня"
    assert [cell.text for cell in html.select("tr > *")] == ["количество", "игроки", "1", "Лев"]
    classify.assert_not_awaited()


@pytest.mark.parametrize("question", [
    "покажи список игроков Беларуси дня за вчера",
    "построй график активности в игре бота за неделю",
    "скажи, кто вчера пользовался этой функцией нашего бота?",
])
def test_normal_question_never_enters_privileged_analytics(question):
    ctx = stats_context()
    ctx.message.text = "Дворецкий, " + question
    assert agent_question(ctx.message, ctx.bot) is None


@pytest.mark.parametrize("text", [
    "Дворецкий, открой игру Беларусь дня",
    "Дворецкий, сколько игроков нужно для дуэли в игре Беларусь дня?",
    "Дворецкий, сколько людей вчера сыграли в Minecraft?",
    "Дворецкий, напомни проверить, кто играл в Беларусь дня",
    BELARUS_QUESTION,
])
def test_other_group_messages_keep_their_normal_route(text):
    ctx = stats_context()
    ctx.message.text = text
    assert agent_question(ctx.message, ctx.bot) is None


async def test_player_list_requires_bot_admin_in_group(monkeypatch):
    ctx = stats_context(admin=False, chat_id=CHAT_ID)
    ctx.repository.chat_settings_for(CHAT_ID).chat_admins.add(DEFAULT_USER_ID)
    ctx.message.text = "/agent " + BELARUS_QUESTION
    query = model(monkeypatch)
    assert await AdminStatsFeature().chat(ctx)
    assert "администраторам бота" in get_reply_text(ctx.message.reply_text)
    query.assert_not_awaited()


async def test_private_question_replies_to_source_message(monkeypatch):
    ctx = stats_context()
    ctx.repository.db.users = [User(100, is_bot=True)]
    model(monkeypatch, MEASURE, REPORT)
    assert await router(monkeypatch, ctx).chat(ctx)
    ctx.message.reply_text.assert_awaited_once()
    report = rendered_reply(ctx.message.reply_text.return_value.edit_text)
    assert "Уникальные пользователи" in report and "— 7" in report
    ctx.bot.send_message.assert_not_awaited()
    expr = ctx.metrics.query.await_args.args[0]
    assert "max by (user_id)" in expr and 'user_id!~"100"' in expr
    assert 'chat_id=~"[1-9][0-9]*"' in expr and "bot_handled_group_messages_total" in expr
    assert ctx.metrics.query.await_args.kwargs == {"strict": True}


async def test_thinking_in_topic_until_report_is_ready(monkeypatch):
    ctx = stats_context()
    ctx.message.is_topic_message = True
    ctx.message.message_thread_id = 42
    ctx.message.chat_id = DEFAULT_USER_ID
    typing = AsyncMock()
    ctx.message.get_bot.return_value.send_chat_action = typing
    status = ctx.message.reply_text.return_value
    pending = asyncio.Event()
    release = asyncio.Event()

    async def calculate_report(*args):
        ctx.message.reply_text.assert_awaited_once()
        assert get_reply_text(ctx.message.reply_text) == "<i>Думаю…</i>"
        pending.set()
        await release.wait()
        return "Семь пользователей"

    monkeypatch.setattr("steward.helpers.tg_streaming.random_phrase", lambda: "Думаю")
    monkeypatch.setattr("steward.helpers.tg_streaming._TYPING_REFRESH", 0.001)
    monkeypatch.setattr("steward.features.admin_stats.answer_stats_question", calculate_report)
    task = asyncio.create_task(AdminStatsFeature().chat(ctx))
    try:
        async with asyncio.timeout(2):
            await pending.wait()
            while typing.await_count < 2:
                await asyncio.sleep(0.001)
        status.edit_text.assert_not_awaited()
        assert typing.await_args.kwargs == dict(chat_id=DEFAULT_USER_ID, action="typing", message_thread_id=42)
    finally:
        release.set()
        await task
    count = typing.await_count
    await asyncio.sleep(0.01)
    assert typing.await_count == count
    assert "Семь пользователей" in get_reply_text(status.edit_text)
    status.delete.assert_not_awaited()


async def test_uneditable_status_delivers_separate_reply(monkeypatch):
    ctx = stats_context()
    status = ctx.message.reply_text.return_value
    status.edit_text.side_effect = BadRequest("message to edit not found")
    model(monkeypatch, MEASURE, REPORT)
    assert await AdminStatsFeature().chat(ctx)
    assert "— 7" in rendered_reply(ctx.message.reply_text)
    status.delete.assert_awaited_once()


@pytest.mark.parametrize("provider", ["nvidia", "openrouter", "failover"])
async def test_explicit_admin_agent_respects_ai_model(monkeypatch, provider):
    ctx = stats_context()
    ctx.message.text = "/agent сравни аудиторию функций за неделю"
    actions = [MEASURE, REPORT]
    nvidia = AsyncMock(side_effect=actions if provider == "nvidia" else RuntimeError("unavailable"))
    openrouter = AsyncMock(side_effect=actions)
    monkeypatch.setattr(ai, "nvidia_is_configured", lambda: provider != "openrouter")
    monkeypatch.setattr(ai, "make_nvidia_query", nvidia)
    monkeypatch.setattr(ai, "make_openrouter_query", openrouter)
    monkeypatch.setattr("steward.features._special.ai_router.check_limit", lambda *a, **kw: True)
    handler = AiRouterHandler([])
    handler.repository = ctx.repository

    assert await handler.chat(ctx)
    assert "— 7" in rendered_reply(ctx.message.reply_text.return_value.edit_text)
    for name, calls, count in [
        ("nvidia", nvidia.await_args_list, 0 if provider == "openrouter" else 2),
        ("openrouter", openrouter.await_args_list, 0 if provider == "nvidia" else 2),
    ]:
        assert len(calls) == count
        assert all(call.args[1] == ai.resolve_model(ai.Model.SMART, name) for call in calls)


async def test_slow_nvidia_leaves_time_for_openrouter(monkeypatch):
    async def stalled(*args, **kwargs):
        await asyncio.Event().wait()

    monkeypatch.setattr(ai, "nvidia_is_configured", lambda: True)
    monkeypatch.setattr(ai, "make_nvidia_query", stalled)
    openrouter = AsyncMock(return_value=REPORT)
    monkeypatch.setattr(ai, "make_openrouter_query", openrouter)
    assert await ai.make_text_query(1, ai.Model.SMART, [], provider_timeout=0.01) == REPORT
    openrouter.assert_awaited_once()


async def test_empty_nvidia_completion_falls_back_to_grok(monkeypatch):
    client = MagicMock()
    choice = client.with_options.return_value.chat.completions.create.return_value.choices[0]
    choice.message.content = "  "
    monkeypatch.setattr(ai, "nvidia_is_configured", lambda: True)
    monkeypatch.setattr(ai, "_ensure_nvidia_client", lambda: client)
    monkeypatch.setattr(ai, "_check_nvidia_limits", lambda uid: None)
    openrouter = AsyncMock(return_value=REPORT)
    monkeypatch.setattr(ai, "make_openrouter_query", openrouter)
    assert await ai.make_text_query(1, ai.Model.SMART, [], provider_timeout=20) == REPORT
    assert openrouter.await_args.args[1] == ai.resolve_model(ai.Model.SMART, "openrouter")


async def test_router_replies_in_chat_when_provider_fails(monkeypatch):
    ctx = stats_context()
    ctx.message.text = "Дворецкий, сравни аудиторию функций за неделю"
    handler = router(monkeypatch, ctx)
    monkeypatch.setattr("steward.features._special.ai_router.make_text_query", AsyncMock(side_effect=TimeoutError))
    assert await handler.chat(ctx)
    ctx.message.reply_text.assert_awaited_once()
    assert "Попробуй чуть позже" in get_reply_text(ctx.message.reply_text)
    ctx.metrics.query.assert_not_awaited()


async def test_chat_admin_cannot_run_agent(monkeypatch):
    ctx = stats_context(admin=False, chat_id=CHAT_ID)
    ctx.repository.chat_settings_for(CHAT_ID).chat_admins.add(DEFAULT_USER_ID)
    query = model(monkeypatch)
    assert await router(monkeypatch, ctx).chat(ctx)
    assert "администраторам бота" in get_reply_text(ctx.message.reply_text)
    query.assert_not_awaited()
    ctx.metrics.query.assert_not_awaited()


async def test_group_member_cannot_continue_public_report(monkeypatch):
    ctx = stats_context(admin=False, chat_id=CHAT_ID)
    ctx.bot.id = 12
    ctx.message.reply_to_message = MagicMock(chat=ctx.message.chat, text="Статистика Дворецкого\nУникальные пользователи — 7")
    ctx.message.reply_to_message.from_user.id = ctx.bot.id
    ctx.message.text = "А за неделю?"
    query = model(monkeypatch)
    assert await AdminStatsFeature().chat(ctx)
    assert "администраторам бота" in get_reply_text(ctx.message.reply_text)
    query.assert_not_awaited()
    ctx.metrics.query.assert_not_awaited()


async def test_revocation_while_model_plans(monkeypatch):
    ctx = from_chat_context(stats_context())

    async def revoke(*args, **kwargs):
        ctx.repository.db.admin_ids.clear()
        return MEASURE

    monkeypatch.setattr(admin_agent, "make_text_query", revoke)
    assert "администраторам" in await answer_stats_question(ctx, "сколько?")
    ctx.metrics.query.assert_not_awaited()


async def test_private_question_compares_observed_counts(monkeypatch):
    ctx = stats_context(chat_id=DEFAULT_USER_ID)
    ctx.message.text = "/agent сравни скачивания сегодня и за доступную историю"
    ctx.metrics.query.side_effect = [[MetricSample({}, 4)], [MetricSample({}, 6)]]
    now = datetime.now(_ZONE).date().isoformat()
    query = model(monkeypatch,
        '{"tool":"measure","queries":[{"metric":"downloads"},{"metric":"downloads","start":"%s","end":"%s"}]}' % (now, now),
        '{"tool":"report","compare":true}',
    )
    assert await router(monkeypatch, ctx).chat(ctx)
    assert "+2 (+50,0%)" in ctx.bot.do_api_request.await_args.kwargs["api_kwargs"]["rich_message"]["html"]
    assert "— 4" in query.await_args.args[2][-1][1]
    ctx.bot.send_message.assert_not_awaited()


async def test_metric_errors_and_empty_series(monkeypatch):
    ctx = from_chat_context(stats_context())
    model(monkeypatch, MEASURE, MEASURE, REPORT)
    ctx.metrics.query.side_effect = [MetricQueryError("offline"), []]
    assert "Не удалось получить" in await answer_stats_question(ctx, "сколько?")
    assert "нет данных" in await answer_stats_question(ctx, "сколько?")


async def test_invalid_tool_does_not_run_query(monkeypatch):
    ctx = from_chat_context(stats_context())
    model(monkeypatch, '{"tool":"raw_query"}',
          '{"tool":"measure","queries":[{"metric":"downloads","promql":"up"}]}',
          '{"tool":"unsupported"}')
    assert "ответить не могу" in await answer_stats_question(ctx, "сколько?")
    ctx.metrics.query.assert_not_awaited()


async def test_known_users_deduplicates_and_scopes_without_metrics():
    ctx = from_chat_context(stats_context(chat_id=CHAT_ID))
    ctx.repository.db.users = [User(3, chat_ids=[CHAT_ID]), User(3), User(4, is_bot=True), User(5)]
    now = datetime.now(_ZONE)
    assert (await _measure(ctx, {"metric": "known_users"}, now)).value == 2
    assert (await _measure(ctx, {"metric": "known_users", "scope": "chat"}, now)).value == 1
    ctx.metrics.query.assert_not_awaited()


async def test_followup_can_query_original_group_from_dm():
    ctx = from_chat_context(stats_context(chat_id=DEFAULT_USER_ID))
    ctx.repository.db.chats.append(Chat(CHAT_ID, "Группа"))
    result = await _measure(ctx, {"metric": "unique_users", "scope": CHAT_ID}, datetime.now(_ZONE))
    assert f"чат {CHAT_ID}" in result.render()
    expr = ctx.metrics.query.await_args.args[0]
    assert f'chat_id="{CHAT_ID}"' in expr and 'action_type="chat"' not in expr


def test_calendar_window_ends_at_local_midnight_or_now():
    now = datetime(2026, 12, 8, 10, 0, tzinfo=_ZONE)
    assert _window({"start": "2026-12-07", "end": "2026-12-07"}, now)[0] == f"[86400s] @ {int(now.replace(hour=0).timestamp())}"
    assert _window({"start": "2026-12-08", "end": "2026-12-08"}, now)[0] == f"[36000s] @ {int(now.timestamp())}"
    with pytest.raises(ValueError):
        _window({"start": "2026-12-07", "end": "2026-12-09"}, now)


async def test_generated_python_runs_in_agent_and_returns_actual_result(monkeypatch):
    ctx = stats_context(chat_id=DEFAULT_USER_ID)
    ctx.metrics.query.side_effect = [[MetricSample({}, 5)], [MetricSample({}, 25)]]
    code = "counts = [r['value'] for r in rows]\nreturn round(100 * counts[0] / counts[1], 1)"
    query = model(monkeypatch,
        '{"tool":"measure","queries":[{"metric":"downloads","scope":"chat"},{"metric":"downloads"}]}',
        json.dumps({"tool": "python", "label": "Доля чата, %", "code": code}),
        REPORT,
    )
    ctx.message.text = "/agent какая доля скачиваний приходится на этот чат?"
    assert await AdminStatsFeature().chat(ctx)
    html = ctx.bot.do_api_request.await_args.kwargs["api_kwargs"]["rich_message"]["html"]
    assert "Доля чата, % — <b>20</b>" in html
    assert "20.0" in query.await_args.args[2][-1][1]


async def test_python_only_receives_detached_data():
    rows = [{"value": 5}]
    assert await calculate("rows.clear()\nreturn len(rows)", rows) == 0
    assert rows == [{"value": 5}]


async def test_python_has_no_host_write_or_credentials(tmp_path, monkeypatch):
    sentinel = tmp_path / "example.txt"
    sentinel.write_text("original")
    monkeypatch.setenv("AGENT_TEST_SETTING", "host-only")
    with pytest.raises(ValueError, match="Permission"):
        await calculate(f"with open({str(sentinel)!r}, 'w') as f:\n    f.write('updated')\nreturn 1", [])
    with pytest.raises(ValueError):
        await calculate(f"from pathlib import Path\nPath({str(sentinel)!r}).unlink()\nreturn 1", [])
    assert sentinel.read_text() == "original"
    with pytest.raises(ValueError):
        await calculate("import os\nreturn os.environ['AGENT_TEST_SETTING']", [])
    with pytest.raises(ValueError):
        await calculate("import socket\nreturn socket.socket()", [])


async def test_python_memory_is_bounded():
    with pytest.raises(ValueError, match="MemoryError"):
        await calculate("return 'x' * 3000000", [])


async def test_python_loop_stops_at_time_limit():
    with pytest.raises(ValueError, match="time limit"):
        await calculate("while True:\n    pass", [])


@pytest.mark.parametrize("reply_to_report", [True, False])
@pytest.mark.parametrize("caption", [False, True])
async def test_agent_dispatch_stays_read_only_even_with_active_session(monkeypatch, reply_to_report, caption):
    ctx = stats_context(chat_id=DEFAULT_USER_ID)
    ctx.bot.id = 12
    if reply_to_report:
        ctx.message.reply_to_message = MagicMock(chat=ctx.message.chat, text="Статистика Дворецкого\nЛюди в базе — 2")
        ctx.message.reply_to_message.from_user.id = ctx.bot.id
        ctx.message.text = "/admin remove 27"
    else:
        ctx.message.text = "/agent удали администратора 27"
    if caption:
        ctx.message.caption, ctx.message.text = ctx.message.text, None
        ctx.message.caption_entities, ctx.message.entities = ctx.message.entities, ()
    ctx.repository.db.admin_ids.add(27)
    ctx.repository.save = AsyncMock()
    writable = MagicMock()
    writable.chat = AsyncMock()
    session = MagicMock()
    session.chat = AsyncMock()
    lookup = MagicMock(return_value=session)
    monkeypatch.setattr("steward.features.routing.try_get_session_handler", lookup)
    model(monkeypatch, '{"tool":"delete"}', '/admin remove 27', '{"tool":"unsupported"}')
    dispatcher = Bot([writable, AdminStatsFeature()], ctx.repository, MagicMock())
    await dispatcher._dispatch_action(ctx, "chat", None)
    lookup.assert_not_called()
    writable.chat.assert_not_awaited()
    ctx.repository.save.assert_not_awaited()
    assert 27 in ctx.repository.db.admin_ids
    assert "ответить не могу" in get_reply_text(ctx.message.reply_text.return_value.edit_text)
