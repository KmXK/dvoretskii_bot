"""Render every registered paginator with non-empty data and parse the emitted message."""
from datetime import datetime, timezone
from unittest.mock import AsyncMock, MagicMock

import pytest

from main import get_handlers
from steward.bot.context import CallbackBotContext
from steward.data.models.bill_v2 import BillPaymentV2, BillPerson
from steward.data.models.channel_subscription import ChannelSubscription
from steward.data.models.chat import Chat
from steward.data.models.feature_request import FeatureRequest
from steward.data.models.incident import Incident
from steward.data.models.reward import Reward
from steward.data.models.role import Role, UserRole
from steward.data.models.todo_item import TodoItem
from steward.data.models.user import User
from steward.delayed_action.reminder import CompletedReminder
from tests.conftest import CHAT_ID, DEFAULT_USER_ID, make_context, make_repository
from tests.telegram_markup import visible_text


SAMPLE = "А_Б <чат> & [команда] * `текст`"
PAGES = {
    ("settings", "notify"): ("", "Уведомления"),
    ("settings", "caps"): (str(CHAT_ID), "/voice_to_video"),
    ("settings", "feats"): (f"{CHAT_ID}|chat_meta", "/debug_msg"),
    ("settings", "admins"): (str(CHAT_ID), "@test_user"),
    ("settings", "roles"): ("", SAMPLE),
    ("settings", "role_view"): ("1", SAMPLE),
    ("bills", "bills_history"): ("all", "История переводов"),
    ("fr", "frs"): ("", SAMPLE),
    ("me", "rewards"): (str(DEFAULT_USER_ID), SAMPLE),
    ("rewards", "rewards"): ("", SAMPLE),
    ("todo", "todos"): (str(CHAT_ID), SAMPLE),
    ("incident", "incidents"): (f"{CHAT_ID}:open", SAMPLE),
    ("subscribe", "subs"): (str(CHAT_ID), "@channel_name"),
    ("remind", "reminders"): ("completed", SAMPLE),
    ("logs", "logs"): ("", "А_Б <чат>"),
}


@pytest.fixture
def repo():
    repo = make_repository()
    db = repo.db
    db.admin_ids.add(DEFAULT_USER_ID)
    db.chats.append(Chat(CHAT_ID, SAMPLE))
    db.users.append(User(DEFAULT_USER_ID, "test_user", [CHAT_ID], reward_ids=[1]))
    db.roles.append(Role(1, SAMPLE, {"feature_request.status"}))
    db.user_roles.append(UserRole(DEFAULT_USER_ID, 1))
    db.rewards.append(Reward(1, SAMPLE, "🏆"))
    db.todo_items.append(TodoItem(1, CHAT_ID, SAMPLE))
    db.incidents.append(Incident(1, CHAT_ID, DEFAULT_USER_ID, SAMPLE, 1.0))
    db.feature_requests.append(FeatureRequest(1, SAMPLE, DEFAULT_USER_ID, SAMPLE, None, None, CHAT_ID))
    db.channel_subscriptions.append(ChannelSubscription(42, "channel_name", CHAT_ID, [], 0, id=1))
    db.bill_persons.extend([BillPerson("a", SAMPLE, DEFAULT_USER_ID), BillPerson("b", SAMPLE)])
    db.bill_payments_v2.append(BillPaymentV2("pay", "a", "b", 123, "confirmed", initiated_chat_id=CHAT_ID))
    now = datetime.now(timezone.utc)
    db.completed_reminders.append(CompletedReminder(1, CHAT_ID, DEFAULT_USER_ID, SAMPLE, now, now))
    return repo


def test_all_registered_paginators_have_a_rendering_case():
    pages = {(f.command, page) for f in get_handlers("example.log") for page in getattr(f, "_paginators", ())}
    assert pages == PAGES.keys()


@pytest.mark.parametrize(("command", "page"), PAGES)
async def test_page_markup(tmp_path, repo, command, page):
    logfile = tmp_path / "example.log"
    logfile.write_text(SAMPLE)
    feature = next(f for f in get_handlers(str(logfile)) if getattr(f, "command", None) == command)
    feature.repository = repo
    context = make_context(command, repo=repo)
    metadata, expected = PAGES[command, page]
    query = MagicMock()
    query.message = context.message
    query.from_user = context.message.from_user
    query.data = feature.page_button(page, "Страница", metadata=metadata).callback_data
    query.edit_message_text = AsyncMock()
    context.update.message = None
    context.update.callback_query = query
    callback = CallbackBotContext(repo, context.bot, context.client, context.update, context.tg_context, context.metrics, query)
    assert await feature.callback(callback)
    params = query.edit_message_text.await_args.kwargs
    assert expected in visible_text(params["text"], params["parse_mode"])


def test_provider_fields_remain_literal_in_formatted_replies():
    from steward.features.birthday import BirthdayFeature
    from steward.features.shazam import _format_track

    url = "https://example.org/song?a=1&b=2"
    track = {"title": SAMPLE, "subtitle": SAMPLE, "hub": {"providers": [
        {"caption": SAMPLE, "actions": [{"uri": url}]},
    ]}}
    assert visible_text(_format_track(track), "HTML").count(SAMPLE) == 3
    date = {"day": 7, "month": 8, "year": 2000, "sources": [url]}
    for message in (
        BirthdayFeature._format_single_cut(SAMPLE, SAMPLE, date),
        BirthdayFeature._format_conflict_view(SAMPLE, SAMPLE, [date]),
        BirthdayFeature._format_conflict_cut(SAMPLE, SAMPLE, [date]),
    ):
        visible = visible_text(message, "HTML")
        assert visible.count(SAMPLE) == 2 and url in visible
