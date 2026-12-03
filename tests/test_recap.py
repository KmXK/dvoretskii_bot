from collections import Counter
from datetime import date, datetime, timedelta, timezone
from io import BytesIO
from unittest.mock import AsyncMock, MagicMock

import pytest
from PIL import Image
from telegram import Message
from telegram.error import EndPointNotFound

from steward.data.models.feature_request import FeatureRequest
from steward.features.recap import RecapFeature
from steward.features.recap.render import render_cards
from steward.features.recap.activity import Activity, Ideas, MSK, PeerRank, load_activity, load_rank
from steward.features.recap.stories import build_stories
from steward.metrics.base import MetricQueryError, MetricSample, MetricSeries
from tests.conftest import CHAT_ID, MockRequest, make_bot, make_context, make_text_context


def metric_stub():
    return MagicMock(query=AsyncMock(return_value=[]), query_range=AsyncMock(return_value=[]))


async def test_calendar_scope_and_current_partial_day():
    now = datetime(2026, 12, 3, 10, 4, tzinfo=MSK)
    metrics = metric_stub()
    midnight_utc = datetime(2026, 12, 3, tzinfo=timezone.utc)
    metrics.query_range.return_value = [
        MetricSeries({"action_type": "reaction"}, [(midnight_utc.timestamp(), 17)]),
    ]
    metrics.query.return_value = [MetricSample({"action_type": "reaction"}, 5),
                                  MetricSample({"download_type": "instagram.com_inline"}, 2),
                                  MetricSample({"download_type": "reels"}, 1)]
    result = await load_activity(metrics, 45, -123, now)
    assert result.actions == {"reaction": 22}
    assert result.days == {date(2026, 12, 2): 17, date(2026, 12, 3): 5}
    assert result.downloads == {"Instagram": 3}
    assert result.download_days == {now.date(): 3}
    expr, first, last, step = metrics.query_range.await_args.args
    assert (first, last, step) == (datetime(2026, 1, 2, tzinfo=timezone.utc).timestamp(), midnight_utc.timestamp(), 86400)
    assert "offset 3h" in expr
    assert all('user_id="45",chat_id="-123"' in call.args[0] and call.kwargs["strict"]
               for call in [metrics.query_range.await_args, *metrics.query.await_args_list])
    assert f"[36240s] @ {int(now.timestamp())}" in metrics.query.await_args_list[0].args[0]


async def test_first_day_does_not_read_previous_year():
    metrics = metric_stub()
    now = datetime(2026, 1, 1, 0, 0, 4, tzinfo=MSK)
    await load_activity(metrics, 45, None, now)
    metrics.query_range.assert_not_awaited()
    for call in metrics.query.await_args_list:
        assert "[4s]" in call.args[0] and "chat_id" not in call.args[0]


def assert_deck(stories):
    assert 7 <= len(stories) <= 10
    assert (stories[0].kind, stories[-1].kind) == ("cover", "summary")
    assert len({s.kind for s in stories}) == len(stories)
    facts = {s.fact for s in stories[1:-1]}
    assert len(set(stories[-1].highlights)) == 3
    assert facts.issuperset(stories[-1].highlights)


def test_personal_stories_and_streak():
    days = Counter({date(2026, 1, day): 12 for day in (1, 3, 4, 5)})
    chatty = build_stories(Activity(Counter(chat=48), days), Ideas())
    assert_deck(chatty)
    by_kind = {s.kind: s for s in chatty}
    assert by_kind["action"].title == "Голос чата"
    assert by_kind["streak"].fact.value == "3" and by_kind["streak"].detail == "3 января — 5 января"
    assert "downloads" not in by_kind

    day = date(2026, 1, 1)
    collector = build_stories(Activity(downloads=Counter({"TikTok": 2}), download_days=Counter({day: 2})), Ideas())
    assert_deck(collector)
    assert "downloads" in {s.kind for s in collector}
    assert "action" not in {s.kind for s in collector}
    assert build_stories(Activity(), Ideas()) == []
    params = dict(name="Я" * 64, as_of=date(2026, 1, 10), scope="Все твои чаты")
    first = render_cards(collector, user_id=1, **params)
    assert first == render_cards(collector, user_id=1, **params)
    assert first[-1] != render_cards(collector, user_id=2, **params)[-1]


def test_busy_profile_keeps_strongest_eight_and_sparse_profile_gets_five():
    day = date(2026, 1, 1)
    days = Counter({day + timedelta(days=i): 5 for i in range(160)})
    busy = Activity(Counter(chat=800), days, Counter({"YouTube": 160, "TikTok": 30}), Counter({day: 190}))
    deck = build_stories(busy, Ideas(Counter({day: 15}), votes=30), PeerRank(1, 20, "chat"))
    assert_deck(deck)
    assert len(deck) == 10 and "peers" in {s.kind for s in deck}
    assert "first" not in {s.kind for s in deck}
    votes = next(s for s in deck if s.kind == "votes")
    assert {fact.label: fact.value for fact in votes.details} == {
        "Предложений": "15", "Голосов на идею": "2", "Дней с идеями": "1",
    }
    for activity, ideas in [(Activity(Counter(chat=1), Counter({day: 1})), Ideas()),
                            (Activity(), Ideas(Counter({day: 1})))]:
        sparse = build_stories(activity, ideas)
        assert_deck(sparse)
        assert len(sparse) == 7


@pytest.mark.parametrize("chat_id", [CHAT_ID, None])
async def test_rank_uses_active_people_same_scope_and_shares_ties(chat_id):
    metrics = metric_stub()
    metrics.query.return_value = [
        MetricSample({"user_id": str(uid)}, count) for uid, count in
        [(1, 12), (2, 12), (3, 56), (4, 0), (5, 800), ("unknown", 200)]
    ]
    activity = Activity(actions=Counter(reaction=12))
    people = {1, 2, 3, 4}
    now = datetime(2026, 2, 1, tzinfo=MSK)
    assert await load_rank(metrics, activity, 1, chat_id, people, now) == PeerRank(2, 3, "reaction", tied=2)
    expr = metrics.query.await_args.args[0]
    assert 'action_type="reaction"' in expr and '[2678400s]' in expr
    assert (f'chat_id="{CHAT_ID}"' in expr) == (chat_id is not None)
    assert await load_rank(metrics, activity, 4, chat_id, people, now) is None
    assert await load_rank(metrics, activity, 1, chat_id, {1, 2, 4}, now) is None


class CaptureUploads(MockRequest):
    async def do_request(self, url, method, request_data=None, **kwargs):
        if url.endswith("/sendRichMessage"):
            self.uploads = request_data.multipart_data
        return await super().do_request(url, method, request_data=request_data, **kwargs)


async def test_command_sends_one_native_carousel_in_topic(monkeypatch):
    renderer = MagicMock(wraps=render_cards)
    monkeypatch.setattr("steward.features.recap.render_cards", renderer)
    metrics = metric_stub()
    metrics.query.return_value = [MetricSample({"download_type": "tiktok"}, 3)]
    ctx = make_context("recap", metrics=metrics)
    now = datetime.now(MSK)
    uid = ctx.message.from_user.id
    for author, chat, stamp in [
        (uid, CHAT_ID, now.timestamp()), (uid + 1, CHAT_ID, now.timestamp()),
        (uid, CHAT_ID - 1, now.timestamp()), (uid, CHAT_ID, (now.replace(month=1, day=1) - timedelta(days=1)).timestamp()),
        (uid, CHAT_ID, None),
    ]:
        ctx.repository.db.feature_requests.append(FeatureRequest(1, "", author, "", stamp, None, chat))
    request = CaptureUploads()
    bot, app = await make_bot(request)
    msg = Message.de_json({
        "message_id": 88, "date": int(now.timestamp()), "text": "/recap",
        "entities": [{"type": "bot_command", "offset": 0, "length": 6}],
        "chat": {"id": CHAT_ID, "type": "supergroup", "title": "Test"},
        "from": {"id": uid, "is_bot": False, "first_name": "Аня <3"},
        "is_topic_message": True, "message_thread_id": 7,
    }, bot)
    ctx.message = ctx.update.effective_message = ctx.update.message = msg
    try:
        assert await RecapFeature().chat(ctx)
        stories = renderer.call_args.args[0]
        assert_deck(stories)
        stats = {s.kind: s.fact.value for s in stories if s.fact}
        assert stats["downloads"] == "3" and stats["ideas"] == "1"
        sent = [(endpoint, params) for endpoint, params in request.calls if endpoint.startswith("send")]
        assert len(sent) == 1
        method, params = sent[0]
        assert method == "sendRichMessage"
        assert params["message_thread_id"] == 7
        assert params["reply_markup"]["inline_keyboard"][0][0]["text"] == "Получить открытку"
        rich = params["rich_message"]
        assert rich["html"].count("<img ") == len(stories) and "Аня &lt;3" in rich["html"]
        for item in rich["media"]:
            attachment = item["media"]["media"].removeprefix("attach://")
            with Image.open(BytesIO(request.uploads[attachment][1])) as im:
                assert im.format == "JPEG" and im.size == (900, 1600)
                im.verify()
    finally:
        await app.shutdown()


@pytest.mark.parametrize("word", ["Рекап", "/рекап"])
async def test_text_triggers_with_no_history(word):
    ctx = make_text_context(word)
    ctx.message.sender_chat = None
    ctx.metrics = metric_stub()
    assert await RecapFeature().chat(ctx)
    assert "пока нет данных" in ctx.message.reply_text.await_args.kwargs["text"]


async def test_outage_and_rejected_slideshow():
    ctx = make_context("recap", metrics=metric_stub())
    ctx.message.sender_chat = None
    ctx.metrics.query_range.side_effect = MetricQueryError()
    ctx.metrics.query.side_effect = MetricQueryError()
    assert await RecapFeature().chat(ctx)
    assert "недоступна" in ctx.message.reply_text.await_args.kwargs["text"]

    ctx.metrics = metric_stub()
    ctx.metrics.query.return_value = [MetricSample({"download_type": "tiktok"}, 3)]
    ctx.message.get_bot.return_value.do_api_request = AsyncMock(side_effect=EndPointNotFound("unsupported"))
    ctx.message.reply_media_group = AsyncMock()
    assert await RecapFeature().chat(ctx)
    album = ctx.message.reply_media_group.await_args.args[0]
    assert 7 <= len(album) <= 10 and "Итоги" in album[0].caption

async def test_saved_ideas_still_work_when_metrics_are_off():
    ctx = make_context("recap", metrics=metric_stub())
    ctx.message.sender_chat = None
    ctx.message.chat.type = "private"
    ctx.message.get_bot.return_value.do_api_request = AsyncMock()
    ctx.metrics.query_range.side_effect = MetricQueryError()
    ctx.metrics.query.side_effect = MetricQueryError()
    ctx.repository.db.feature_requests.append(FeatureRequest(
        1, "", ctx.message.from_user.id, "", datetime.now(MSK).timestamp(), None, CHAT_ID,
    ))
    assert await RecapFeature().chat(ctx)
    rich = ctx.message.get_bot.return_value.do_api_request.await_args.kwargs["api_kwargs"]["rich_message"]
    assert rich["html"].count("<img ") == 7 and "только итоги по предложениям" in rich["html"]

async def test_share_reuses_exact_last_photo_without_recomputing():
    ctx = MagicMock()
    message = ctx.callback_query.message
    message.has_protected_content = False
    message.reply_photo = AsyncMock()
    ctx.toast = AsyncMock()
    def photo(file_id, size):
        return {"file_id": file_id, "width": size, "height": size}
    message.to_dict.return_value = {"rich_message": {"blocks": [
        {"type": "slideshow", "blocks": [
            {"type": "photo", "photo": [photo("cover", 900)]},
            {"type": "photo", "photo": [photo("final-large", 900), photo("thumb", 64)]},
        ]},
        {"type": "paragraph"},
    ]}}
    await RecapFeature().share(ctx, 123)
    message.reply_photo.assert_awaited_once_with("final-large", protect_content=False)
    message.to_dict.return_value = {}
    await RecapFeature().share(ctx, 123)
    ctx.toast.assert_awaited_once()
