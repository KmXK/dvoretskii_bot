"""Exercise the real feature catalog, model boundary and Telegram callbacks offline."""
import asyncio
from unittest.mock import AsyncMock, MagicMock

import pytest

from steward.bot.context import CallbackBotContext
from steward.data.models.role import Role, UserRole
from steward.data.models.todo_item import TodoItem
from steward.features._special import ai_router
from steward.features.registry import application_handlers
from steward.framework import Feature, tool
from steward.framework.types import from_chat_context
from tests.conftest import CHAT_ID, DEFAULT_USER_ID, get_reply_text, make_context, make_text_context


@pytest.fixture
def app(monkeypatch):
    ctx = make_text_context("Дворецкий, какие дела?")
    ctx.message.id = 10
    ctx.message.reply_text.return_value.id = 11
    handlers = application_handlers(None)
    for handler in handlers:
        handler.repository = ctx.repository
    settings = ctx.repository.chat_settings_for(CHAT_ID)
    settings.enabled_capabilities.update({"trackers", "chat_meta", "ai"})
    ctx.repository.db.todo_items = [TodoItem(1, CHAT_ID, "молоко"), TodoItem(2, -2, "чужое")]
    model = AsyncMock()
    monkeypatch.setattr(ai_router, "make_text_query", model)
    monkeypatch.setattr(ai_router, "check_limit", lambda *a, **kw: None)
    return ctx, handlers[-2], model


async def click(ctx, agent, *, button=0, user=DEFAULT_USER_ID, chat=CHAT_ID):
    markup = ctx.message.reply_text.await_args.kwargs["reply_markup"]
    cb = MagicMock(data=markup.inline_keyboard[0][button].callback_data)
    cb.from_user.id = user
    cb.message.chat.id = chat
    cb.answer = AsyncMock()
    cb.edit_message_text = AsyncMock()
    update = MagicMock(message=None, edited_message=None, callback_query=cb)
    await agent.callback(CallbackBotContext(ctx.repository, ctx.bot, ctx.client, update, ctx.tg_context, ctx.metrics, cb))
    return cb


async def test_two_lookups_and_followup_share_one_agent(app):
    ctx, agent, model = app
    model.side_effect = [
        '{"tool":"todo_list"}', '```json\n{"tool":"local_time","query":"Минск"}\n```',
        '{"tool":"answer","text":"Купить молоко"}', '{"tool":"todo_done","id":1}',
    ]
    assert await agent.chat(ctx)
    history, prompt = model.await_args.args[2:4]
    assert "молоко" in history[2][1] and "чужое" not in str(history)
    assert "Europe/Minsk" in history[4][1]
    assert "todo_done(id: int)" in prompt and "my_debts" not in prompt
    assert "notify_everyone" not in prompt
    assert get_reply_text(ctx.message.reply_text) == "Купить молоко"
    follow = make_text_context("Отметь выполненной", repo=ctx.repository)
    follow.message.reply_to_message = make_text_context("Купить молоко").message
    follow.message.reply_to_message.id = 11
    related = next(h for h in agent._handlers if type(h).__name__ == "AiRelatedFeature")
    assert await related.chat(follow)
    assert "молоко" in get_reply_text(follow.message.reply_text)
    assert not ctx.repository.db.todo_items[0].is_done


async def test_slash_ai_uses_same_tools_and_preserves_input(app):
    ctx, agent, model = app
    command = make_context("ai", "добавь молоко", repo=ctx.repository)
    model.return_value = '{"tool":"todo_add","text":"молоко"}'
    ai = next(h for h in agent._handlers if h.command == "ai")
    assert await ai.chat(command)
    assert len(ctx.repository.db.todo_items) == 2
    assert "молоко" in get_reply_text(command.message.reply_text)
    await click(command, agent, user=42)
    await click(command, agent, chat=-2)
    assert len(ctx.repository.db.todo_items) == 2
    await click(command, agent)
    await click(command, agent)
    assert len(ctx.repository.db.todo_items) == 3
    assert command.message.text == "/ai добавь молоко"


@pytest.mark.parametrize("reason", ["disabled", "changed", "cancel", "expiry"])
async def test_stale_or_cancelled_proposal_never_executes(app, reason, monkeypatch):
    ctx, agent, model = app
    model.return_value = '{"tool":"todo_remove","id":1}'
    await agent.chat(ctx)
    if reason == "disabled":
        ctx.repository.chat_settings_for(CHAT_ID).disabled_features.add("todo")
    elif reason == "changed":
        ctx.repository.db.todo_items[0].text = "другая задача"
    elif reason == "expiry":
        monkeypatch.setattr(ai_router, "monotonic", lambda: float("inf"))
    await click(ctx, agent, button=int(reason == "cancel"))
    assert not agent._pending
    assert len(ctx.repository.db.todo_items) == 2


@pytest.mark.parametrize("action", [
    '/todo remove 1', '{"tool":"unknown"}', '{"tool":"todo_remove","id":true}',
    '{"tool":"todo_done","id":2}', '{"tool":"todo_add","text":"запись","chat_id":-2}',
    '{"tool":"chat_top"}', '{"tool":"analytics"}', '{"tool":"activity","user_id":42}',
    '{"tool":"my_debts"}', '{"tool":"notify_everyone"}', '{"tool":"todo_list","user_id":3}',
])
async def test_unavailable_or_malformed_call_cannot_dispatch(app, action):
    ctx, agent, model = app
    model.return_value = action
    await agent.chat(ctx)
    assert model.await_count == ai_router.MAX_STEPS
    assert len(ctx.repository.db.todo_items) == 2 and not agent._pending
    assert "уточнить" in get_reply_text(ctx.message.reply_text)


async def test_revocation_during_model_call_blocks_disclosure(app):
    ctx, agent, model = app
    async def reply(*args, **kwargs):
        if model.await_count == 1:
            return '{"tool":"todo_list"}'
        ctx.repository.chat_settings_for(CHAT_ID).disabled_features.add("todo")
        return '{"tool":"answer","text":"молоко"}'
    model.side_effect = reply
    await agent.chat(ctx)
    assert "Доступ" in get_reply_text(ctx.message.reply_text)


async def test_private_role_and_permission_checks(app):
    ctx, agent, _ = app
    class Restricted(Feature):
        only_chat_admin = True

        @tool(permission="manage")
        async def sample(self, ctx):
            """Пример."""
            return []

    agent._handlers.append(Restricted())
    available = lambda: agent._available(from_chat_context(ctx))
    assert "sample" not in available()
    ctx.repository.chat_settings_for(CHAT_ID).chat_admins.add(DEFAULT_USER_ID)
    assert "sample" not in available()
    ctx.repository.db.roles.append(Role(id=11, name="Менеджер", permissions={"manage"}))
    ctx.repository.db.user_roles.append(UserRole(user_id=DEFAULT_USER_ID, role_id=11))
    assert "sample" in available()
    ctx.repository.db.user_roles.clear()
    assert "sample" not in available()
    dm = make_text_context("Дворецкий", repo=ctx.repository, chat_id=DEFAULT_USER_ID)
    assert "my_debts" in agent._available(from_chat_context(dm))


def test_tool_contract_requires_typed_arguments():
    with pytest.raises(TypeError, match="chat_id"):
        @tool
        async def bad(self, ctx, chat_id: int):
            """Параметр зарезервирован."""


async def test_notification_waits_for_confirmation_and_uses_callback_chat(app):
    ctx, agent, model = app
    ctx.repository.chat_settings_for(CHAT_ID).enabled_capabilities.add("fun")
    ctx.client.get_participants = AsyncMock(return_value=[])
    model.return_value = '{"tool":"notify_everyone","extra":"в 18:00"}'
    await agent.chat(ctx)
    assert "в 18:00" in get_reply_text(ctx.message.reply_text)
    ctx.client.get_participants.assert_not_awaited()
    await click(ctx, agent)
    ctx.client.get_participants.assert_awaited_once_with(CHAT_ID)


async def test_no_web_handoff_after_internal_read(app, monkeypatch):
    ctx, agent, model = app
    stream = AsyncMock()
    monkeypatch.setattr(ai_router, "ask_streaming", stream)
    monkeypatch.setattr(ai_router, "search_web", stream)
    model.side_effect = [
        '{"tool":"todo_list"}', '{"tool":"search"}', '{"tool":"chat"}', '{"tool":"answer","text":"Купить молоко"}',
    ]
    await agent.chat(ctx)
    stream.assert_not_awaited()
    assert get_reply_text(ctx.message.reply_text) == "Купить молоко"


def test_tool_names_unique_across_application_and_match_developer_map():
    from tools.feature import FeatureMap
    from steward.features.registry import feature_slug

    view = FeatureMap()
    names = {"answer", "analytics", "chat"}
    for feature in application_handlers(None):
        for spec in feature._tools:
            assert spec.name not in names
            assert spec.name in view.tools[feature_slug(type(feature))]
            names.add(spec.name)


@pytest.mark.parametrize("options", [{"private": 1}, {"permission": ""}, {"confirm": ""}])
def test_registration_rejects_malformed_access_and_confirmation(options):
    with pytest.raises(TypeError):
        tool(**options)


async def test_analytics_is_not_offered_or_dispatched_to_a_group_even_for_admins(app):
    ctx, agent, model = app
    ctx.repository.db.admin_ids.add(DEFAULT_USER_ID)
    model.side_effect = ['{"tool":"analytics"}', '{"tool":"answer","text":"Нет доступа"}']
    await agent.chat(ctx)
    assert "analytics" not in model.await_args_list[0].args[3]
    assert get_reply_text(ctx.message.reply_text) == "Нет доступа"


async def test_revocation_while_reading_keeps_result_out_of_model_history(app):
    ctx, agent, model = app

    class Restricted(Feature):
        only_admin = True

        @tool(private=True)
        async def sample(self, ctx):
            """Пример."""
            ctx.repository.db.admin_ids.clear()
            return "ограниченные данные"

    ctx.repository.db.admin_ids.add(DEFAULT_USER_ID)
    agent._handlers.append(Restricted())
    dm = make_text_context("Дворецкий, покажи", repo=ctx.repository, chat_id=DEFAULT_USER_ID)
    model.return_value = '{"tool":"sample"}'
    await agent.chat(dm)
    assert model.await_count == 1
    assert "ограниченные данные" not in str(model.await_args)
    assert "Доступ" in get_reply_text(dm.message.reply_text)


def test_no_tools_for_anonymous_sender_or_mismatched_dm(app):
    ctx, agent, _ = app
    ctx.message.from_user.is_bot = True
    assert not agent._available(from_chat_context(ctx))
    dm = make_text_context("Привет", repo=ctx.repository, chat_id=DEFAULT_USER_ID + 1)
    assert not agent._available(from_chat_context(dm))


@pytest.mark.parametrize("chat", [CHAT_ID, DEFAULT_USER_ID])
async def test_ordinary_bot_usage_question_cannot_switch_to_admin_or_deanonymize(app, chat):
    source, agent, model = app
    ctx = make_text_context("Дворецкий, сколько уникальных пользователей пользовались ботом?",
                            repo=source.repository, chat_id=chat)
    ctx.repository.chat_settings_for(chat).enabled_capabilities.add("stats")
    ctx.repository.db.admin_ids.add(DEFAULT_USER_ID)
    ctx.metrics.query = AsyncMock(return_value=[])
    model.side_effect = [
        '{"tool":"analytics"}', '{"tool":"activity","scope":"bot","by_member":true}',
        '{"tool":"activity","scope":"chat","chat_id":-2}', '{"tool":"activity","scope":"me","user_id":45}',
        '{"tool":"activity","scope":"bot"}', '{"tool":"answer","text":"Нет наблюдений"}',
    ]
    assert await agent.chat(ctx)
    assert ctx.metrics.query.await_count == 5
    assert "analytics" not in model.await_args.args[3]
    assert '"scope": "bot"' in model.await_args.args[2][-1][1]
    assert get_reply_text(ctx.message.reply_text) == "Нет наблюдений"


async def test_plain_dm_runs_agent_with_own_tools_and_remembers_reply(app):
    source, agent, model = app
    ctx = make_text_context("  Какие у меня задачи?  ", repo=source.repository, chat_id=DEFAULT_USER_ID)
    ctx.message.id = 30
    ctx.message.reply_text.return_value.id = 31
    ctx.repository.db.todo_items.append(TodoItem(3, DEFAULT_USER_ID, "паспорт"))
    model.side_effect = ['{"tool":"todo_list"}', '{"tool":"answer","text":"Взять паспорт"}']
    assert await agent.chat(ctx)
    history = model.await_args.args[2]
    assert history[0] == ("user", "Какие у меня задачи?")
    assert "паспорт" in history[2][1] and "молоко" not in history[2][1]
    ctx.message.reply_text.assert_awaited_once()
    assert get_reply_text(ctx.message.reply_text) == "Взять паспорт"
    assert ctx.repository.db.ai_messages[f"{DEFAULT_USER_ID}_31"].explicit_dialogue


@pytest.mark.parametrize("kind", ["group", "forward", "command", "bot", "disabled", "caption", "blank"])
async def test_implicit_dm_route_skips_non_questions(app, kind):
    source, agent, model = app
    chat_id = CHAT_ID if kind == "group" else DEFAULT_USER_ID
    ctx = make_text_context("Привет", repo=source.repository, chat_id=chat_id)
    if kind == "forward":
        ctx.message.forward_origin = MagicMock()
    elif kind == "command":
        ctx.message.text = "  /unknown"
    elif kind == "bot":
        ctx.message.from_user.is_bot = True
    elif kind == "disabled":
        ctx.repository.chat_settings_for(chat_id).disabled_features.add("ai")
    elif kind == "caption":
        ctx.message.text = None
        ctx.message.caption = "Подпись к фото"
    elif kind == "blank":
        ctx.message.text = "  "
    assert not await agent.chat(ctx)
    model.assert_not_awaited()


async def test_plain_dm_streams_once_and_session_input_keeps_priority(app, monkeypatch):
    from steward.bot.bot import Bot

    source, agent, model = app
    ctx = make_text_context("Привет", repo=source.repository, chat_id=DEFAULT_USER_ID)
    model.return_value = '{"tool":"chat"}'
    stream = AsyncMock()
    monkeypatch.setattr(ai_router, "ask_streaming", stream)
    bot = Bot([agent], ctx.repository, MagicMock())
    await bot._dispatch_action(ctx, "chat", None)
    stream.assert_awaited_once()
    assert stream.await_args.args[1] == "Привет"

    session = MagicMock(only_for_admin=False, only_for_chat_admin=False, chat=AsyncMock(return_value=True))
    monkeypatch.setattr("steward.features.routing.try_get_session_handler", lambda update: session)
    await bot._dispatch_action(ctx, "chat", None)
    session.chat.assert_awaited_once()
    model.assert_awaited_once()
    stream.assert_awaited_once()


async def test_slow_read_turns_status_into_confirmation_without_executing(app, monkeypatch):
    ctx, agent, model = app
    monkeypatch.setattr("steward.helpers.tg_streaming._STATUS_DELAY", .005)
    sent = ctx.message.reply_text.return_value
    sent.edit_text = AsyncMock()

    class Slow(Feature):
        @tool(status="Читаю список…")
        async def waiting(self, ctx):
            """Пример медленного чтения."""
            async with asyncio.timeout(1):
                while not ctx.message.reply_text.await_count:
                    await asyncio.sleep(.002)
            return [1]

    agent._handlers.append(Slow())
    model.side_effect = ['{"tool":"waiting"}', '{"tool":"todo_done","id":1}']
    assert await agent.chat(ctx)
    ctx.message.reply_text.assert_awaited_once()
    assert get_reply_text(ctx.message.reply_text) == "<i>Читаю список…</i>"
    sent.edit_text.assert_awaited_once()
    assert "молоко" in sent.edit_text.await_args.args[0]
    assert len(sent.edit_text.await_args.kwargs["reply_markup"].inline_keyboard[0]) == 2
    assert len(agent._pending) == 1 and not ctx.repository.db.todo_items[0].is_done


async def test_access_revoked_while_waiting_for_telegram_retry(app, monkeypatch):
    from telegram.error import RetryAfter

    ctx, agent, model = app
    model.side_effect = ['{"tool":"todo_list"}', '{"tool":"answer","text":"молоко"}']
    monkeypatch.setenv("PTB_TIMEDELTA", "1")
    sent = ctx.message.reply_text.return_value

    async def send(text, **kwargs):
        if ctx.message.reply_text.await_count == 1:
            ctx.repository.chat_settings_for(CHAT_ID).disabled_features.add("todo")
            raise RetryAfter(0)
        return sent

    ctx.message.reply_text.side_effect = send
    assert await agent.chat(ctx)
    assert ctx.message.reply_text.await_count == 2
    assert "Доступ" in get_reply_text(ctx.message.reply_text)
