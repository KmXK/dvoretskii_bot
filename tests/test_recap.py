import json
from collections import Counter
from datetime import date, datetime, timedelta, timezone
from io import BytesIO
from unittest.mock import AsyncMock, MagicMock

import pytest
from PIL import Image
from telegram import Message
from telegram.error import EndPointNotFound, NetworkError

from steward.data.models.feature_request import FeatureRequest
from steward.data.models.db import Database, parse_from_dict, serialize_to_dict
from steward.data.repository import JsonEncoder
from steward.delayed_action.recap import RecapNotice
from steward.features.db import DbFeature
from steward.features.recap import RecapFeature
from steward.features.recap.render import render_cards
from steward.features.recap.activity import Activity, Ideas, MSK, PeerRank, load_activity, load_rank
from steward.features.recap.stories import build_stories
from steward.metrics.base import MetricQueryError, MetricSample, MetricSeries
from tests.conftest import CHAT_ID, MockRequest, make_bot, make_context, make_text_context


@pytest.fixture
def recap_clock(monkeypatch):
    clock = MagicMock(wraps=datetime)
    clock.now.return_value = datetime(2026, 12, 3, 10, tzinfo=MSK)
    monkeypatch.setattr("steward.features.recap.datetime", clock)
    monkeypatch.setattr("steward.delayed_action.recap.datetime", clock)
    return clock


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


async def test_command_sends_one_native_carousel_in_topic(monkeypatch, recap_clock):
    renderer = MagicMock(wraps=render_cards)
    monkeypatch.setattr("steward.features.recap.render_cards", renderer)
    metrics = metric_stub()
    metrics.query.return_value = [MetricSample({"download_type": "tiktok"}, 3)]
    ctx = make_context("recap", metrics=metrics)
    now = recap_clock.now.return_value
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
async def test_text_triggers_with_no_history(word, recap_clock):
    ctx = make_text_context(word)
    ctx.message.sender_chat = None
    ctx.metrics = metric_stub()
    assert await RecapFeature().chat(ctx)
    assert "пока нет данных" in ctx.message.reply_text.await_args.kwargs["text"]


async def test_outage_and_rejected_slideshow(recap_clock):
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

async def test_saved_ideas_still_work_when_metrics_are_off(recap_clock):
    ctx = make_context("recap", metrics=metric_stub())
    ctx.message.sender_chat = None
    ctx.message.chat.type = "private"
    ctx.message.get_bot.return_value.do_api_request = AsyncMock()
    ctx.metrics.query_range.side_effect = MetricQueryError()
    ctx.metrics.query.side_effect = MetricQueryError()
    ctx.repository.db.feature_requests.append(FeatureRequest(
        1, "", ctx.message.from_user.id, "", recap_clock.now.return_value.timestamp(), None, CHAT_ID,
    ))
    assert await RecapFeature().chat(ctx)
    rich = ctx.message.get_bot.return_value.do_api_request.await_args.kwargs["api_kwargs"]["rich_message"]
    assert rich["html"].count("<img ") == 7 and "только итоги по предложениям" in rich["html"]

async def test_share_reuses_exact_last_photo_without_recomputing(recap_clock):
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


def test_six_similar_chat_profiles_get_different_sets_and_repeatable_stories():
    days = Counter({date(2026, 1, 1) + timedelta(days=i): 8+i%7 for i in range(0, 200, 3)})
    activity = Activity(Counter(chat=days.total()-80, reaction=80), days)
    decks = [build_stories(activity, Ideas(), user_id=uid) for uid in range(1, 7)]
    assert len({frozenset(s.kind for s in deck[1:-1]) for deck in decks}) == 6
    for uid, deck in enumerate(decks, 1):
        assert_deck(deck)
        assert build_stories(activity, Ideas(), user_id=uid) == deck
        for story in deck:
            if story.kind == "best_week":
                assert sum(n for _, n in story.chart) == int(story.fact.value)
            if story.kind == "milestone":
                day = sorted(days)[49]
                assert story.fact.value == f"{day.day} мая"


async def test_personal_download_gallery_scope_selection_and_unavailable_thumbnail(monkeypatch):
    from steward.data.models.download_preview import DownloadPreview
    from steward.features.recap.gallery import load_prints
    from steward.helpers.download_previews import recent_previews, remember_preview

    now = datetime.now(MSK)
    start = now.replace(month=1, day=1, hour=0, minute=0, second=0, microsecond=0)
    # Spread timestamps within the current calendar year, including on January 1.
    step = (now-start)/20
    records = []
    for user, chat, source, file, moment in [
        (1, 42, "youtube", "yt", start), (1, 42, "reels", "old", start-timedelta(seconds=1)),
        (1, 43, "youtube", "other-chat", start+step), (2, 42, "youtube", "other-user", start+step),
        (1, None, "tiktok", "inline", start+step), (1, 42, "reels", "ig", start+step*3),
        (1, 42, "tiktok", "expired", start+step*5), (1, 42, "youtube", "yt", start+step*4),
    ]:
        remember_preview(records, DownloadPreview(user, chat, source, file, moment))
    stored = json.dumps(serialize_to_dict(Database(download_previews=records)), cls=JsonEncoder)
    restored = parse_from_dict(json.loads(stored)).download_previews
    assert recent_previews([], 1, 42, now) == []
    group = recent_previews(restored, 1, 42, now)
    assert [r.file_id for r in group] == ["expired", "yt", "ig"]
    assert {r.file_id for r in recent_previews(restored, 1, None, now)} == {"expired","yt","ig","other-chat","inline"}
    media = BytesIO()
    Image.new("RGB", (380, 250), "tomato").save(media, format="JPEG")
    async def download(bot, file_id):
        return b"invalid" if file_id == "expired" else media.getvalue()
    monkeypatch.setattr("steward.features.recap.gallery.fetch_tg_file_bytes", download)
    deck = build_stories(Activity(downloads=Counter(YouTube=9, Instagram=1),
                                  download_days=Counter({now.date(): 10})), Ideas())
    prints = await load_prints(None, group, deck)
    assert [p.source for p in prints] == ["YouTube", "Instagram"]
    card = next(s for s in deck if s.kind == "downloads")
    params = dict(user_id=1, as_of=now.date(), name="Тест", scope="В этом чате")
    assert render_cards([card], prints=prints, **params) != render_cards([card], **params)
    assert await load_prints(None, group, []) == []


async def test_chat_and_inline_remember_the_requester_and_source(monkeypatch):
    from steward.bot import inline_download
    from steward.features.download import DownloadFeature
    from steward.features.download.video_cache import CachedMedia
    from steward.helpers.download_previews import thumbnail_id

    url = "https://youtube.com/shorts/abcdefghijk"
    request = make_text_context(url)
    now = datetime.now(MSK)
    request.message = request.update.message = request.update.effective_message = Message.de_json({
        "message_id": 88, "date": int(now.timestamp()), "text": url,
        "chat": {"id": CHAT_ID, "type": "supergroup", "title": "Test"},
        "from": {"id": 987, "is_bot": False, "first_name": "Test"},
    }, None)
    request.metrics = metric_stub()
    loader = AsyncMock(return_value="yt-thumb")
    monkeypatch.setattr("steward.features.download.build_dispatch", lambda _: {"youtube.com": [loader]})
    monkeypatch.setattr("steward.features.download.check_limit", lambda *args: None)
    feature = DownloadFeature()
    feature.repository = request.repository
    assert await feature.on_url(request)
    entry, = request.repository.db.download_previews
    assert (entry.user_id, entry.chat_id, entry.file_id, entry.source) == (987, CHAT_ID, "yt-thumb", "youtube")

    results = inline_download._to_results([CachedMedia("original", kind="photo", thumbnail_id="small")],
                                          "https://pin.it/example", "pin.it")
    chosen = MagicMock(result_id=results[0].id, inline_message_id=None)
    chosen.from_user.id = 765
    assert await inline_download.handle_chosen_inline_result(chosen, None, request.repository)
    assert any((e.user_id, e.chat_id, e.file_id) == (765, None, "small")
               for e in request.repository.db.download_previews)
    sizes = [dict(file_id=str(n), width=n, height=n) for n in (90, 320, 1280)]
    assert thumbnail_id({"rich_message": {"blocks": [{"type": "slideshow", "blocks": [{"photo": sizes}]}]}}) == "320"
    assert thumbnail_id({"video": {"file_id": "original", "thumbnail": sizes[0]}}) == "90"


@pytest.mark.parametrize(("stamp", "admin", "opened"), [
    ("2027-11-29T09:00:00+03:00", False, False),
    ("2027-12-01T08:59:59+03:00", False, False),
    ("2027-12-01T09:00:00+03:00", False, True),
    ("2027-12-31T23:59:59+03:00", False, True),
    ("2027-12-31T21:00:00+00:00", False, False),
    ("2028-01-01T00:00:00+03:00", True, True),
])
async def test_season_access(stamp, admin, opened, recap_clock):
    recap_clock.now.return_value = datetime.fromisoformat(stamp).astimezone(MSK)
    metrics = metric_stub()
    ctx = make_context("recap", metrics=metrics)
    ctx.message.sender_chat = None
    if admin:
        ctx.repository.db.admin_ids.add(ctx.message.from_user.id)
    assert await RecapFeature().chat(ctx)
    reply = ctx.message.reply_text.await_args.kwargs["text"]
    if opened:
        assert "пока нет данных" in reply
    else:
        assert "1 декабря в 09:00 МСК" in reply
        metrics.query.assert_not_awaited()
        metrics.query_range.assert_not_awaited()


async def test_closed_recap_word_and_postcard(recap_clock):
    recap_clock.now.return_value = datetime(2027, 11, 30, tzinfo=MSK)
    ctx = make_text_context("Рекап")
    ctx.message.sender_chat = None
    assert await RecapFeature().chat(ctx)
    assert "1 декабря" in ctx.message.reply_text.await_args.kwargs["text"]

    callback = MagicMock(repository=ctx.repository, user_id=ctx.message.from_user.id)
    callback.toast = AsyncMock()
    await RecapFeature().share(callback, callback.user_id)
    callback.toast.assert_awaited_once()
    callback.callback_query.message.to_dict.assert_not_called()


async def test_annual_notices_survive_restart_and_retry(recap_clock):
    ctx = make_context("recap")
    feature = RecapFeature()
    feature.repository = ctx.repository
    await feature.init()
    raw = json.dumps(serialize_to_dict(ctx.repository.db), cls=JsonEncoder)
    ctx.repository.db = parse_from_dict(json.loads(raw))
    await feature.init()
    notice, = ctx.repository.db.delayed_actions
    assert isinstance(notice, RecapNotice)
    ctx.repository.chat_settings_for(notice.chat_id).enabled_capabilities.add("stats")
    ctx.bot.send_message = AsyncMock()
    for year in (2027, 2028):
        prepare = datetime(year, 11, 29, 9, tzinfo=MSK)
        opening = datetime(year, 12, 1, 9, tzinfo=MSK)
        assert notice.generator.get_next(recap_clock.now.return_value) == prepare
        recap_clock.now.return_value = prepare
        ctx.bot.send_message.side_effect = NetworkError("offline")
        await notice.execute(ctx)
        retry = notice.generator.get_next(prepare)
        assert prepare < retry < opening
        ctx.bot.send_message.side_effect = None
        recap_clock.now.return_value = retry
        await notice.execute(ctx)
        chat, message = ctx.bot.send_message.await_args.args
        assert chat == DbFeature.TARGET_CHAT_ID and "подготовить /recap" in message
        assert notice.generator.get_next(retry) == opening
        recap_clock.now.return_value = opening
        await notice.execute(ctx)
        chat, message = ctx.bot.send_message.await_args.args
        assert chat == DbFeature.TARGET_CHAT_ID and "открыт для всех" in message
        assert notice.generator.get_next(opening) == prepare.replace(year=year + 1)
