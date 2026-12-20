import json
from contextlib import asynccontextmanager
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import pytest

from steward.delayed_action import channel_subscription as delivery
from steward.features import subscribe
from steward.features.download import video_summary
from steward.helpers.tiktok import TikTokProfile, fetch_profile, resolve_username
from tests.conftest import CHAT_ID, invoke, make_context, make_repository, make_text_update


async def test_subscribe_then_link_and_retry_delivery(monkeypatch):
    repo = make_repository()
    feature = subscribe.SubscribeFeature()
    feature.repository = repo
    ctx = make_context("subscribe", repo=repo)
    profile = TikTokProfile(456, "demo", {9: "old", 2: "pinned"})
    read_profile = AsyncMock(return_value=profile)
    monkeypatch.setattr(subscribe, "fetch_profile", read_profile)
    monkeypatch.setattr(delivery, "fetch_profile", read_profile)
    assert await feature.chat(ctx)

    def followup(user_id):
        ctx.update = make_text_update("https://www.tiktok.com/@demo/video/2", user_id=user_id)
        ctx.message = ctx.update.message
        return feature.chat(ctx)

    author = ctx.message.from_user.id
    assert not await followup(author + 1)
    assert await followup(author)
    sub, = repo.db.channel_subscriptions
    action, = repo.db.delayed_actions
    assert (sub.channel_username, sub.last_post_id, sub.chat_id) == ("demo", 9, CHAT_ID)
    assert action.subscription_id == sub.id

    reply, _ = await invoke(subscribe.SubscribeFeature, "/subscribe https://www.tiktok.com/@demo", repo)
    assert "уже подписан" in reply
    assert len(repo.db.delayed_actions) == 1

    downloaded = []
    async def download(session, url, file):
        downloaded.append(url)
        file.write(b"mp4")
        file.seek(0)
        return True

    monkeypatch.setattr(delivery, "_download_tiktok_mp4", download)
    profile.videos.update({13: "third", 11: "second"})
    bot = AsyncMock()
    bot.send_video.side_effect = [None, TimeoutError()]
    context = SimpleNamespace(repository=repo, bot=bot)
    await action.execute(context)
    bot.send_video.assert_not_awaited()
    repo.chat_settings_for(CHAT_ID).enabled_capabilities.add("trackers")
    await action.execute(context)
    assert sub.last_post_id == 11
    bot.send_video.side_effect = None
    repo.chat_settings_for(CHAT_ID).enabled_capabilities.add("transcribe")
    monkeypatch.setattr(video_summary, "check_limit", MagicMock())

    analyzed = []

    async def analyze(sent, path, caption):
        analyzed.append((sub.last_post_id, path.read_bytes(), caption))
        raise TimeoutError()

    monkeypatch.setattr(video_summary, "update_video_caption", analyze)
    await action.execute(context)
    await action.execute(context)
    assert analyzed == [(13, b"mp4", "https://www.tiktok.com/@demo/video/13")]
    assert sub.last_post_id == 13
    assert downloaded == ["second", "third", "third"]
    assert bot.send_video.call_args.kwargs["chat_id"] == CHAT_ID

    await invoke(subscribe.SubscribeFeature, f"/subscribe remove {sub.id}", repo)
    assert not repo.db.channel_subscriptions and not repo.db.delayed_actions


async def test_short_link_and_profile_embed():
    state = {"source": {"data": {"/embed/@demo": {
        "userInfo": {"id": "456", "uniqueId": "demo", "privateAccount": False},
        "videoList": [
            {"id": "15", "playAddr": "video", "authorUniqueId": "demo"},
            {"id": "12", "playAddr": "private", "privateItem": True},
        ],
    }}}}
    response = MagicMock()
    response.status = 302
    response.headers = {"Location": "https://www.tiktok.com/@demo/video/123?share=1"}
    response.text = AsyncMock(return_value=(
        f'<script id="__FRONTITY_CONNECT_STATE__" type="application/json">{json.dumps(state)}</script>'
    ))

    @asynccontextmanager
    async def get(url, **kwargs):
        yield response

    session = SimpleNamespace(get=get)
    assert await resolve_username(session, "https://vm.tiktok.com/AbC/") == "demo"
    assert await fetch_profile(session, "demo") == TikTokProfile(456, "demo", {15: "video"})
    response.headers["Location"] = "https://example.com/@someone/video/1"
    with pytest.raises(ValueError):
        await resolve_username(session, "https://vm.tiktok.com/AbC/")
