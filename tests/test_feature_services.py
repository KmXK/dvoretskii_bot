"""Exercise the Telegram and HTTP adapters against the same feature operations."""
import json
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import pytest

from steward.features import exchange_rates, translate
from steward.features.exchange_rates import http as exchange_http, service as rates
from steward.features.google_drive import GoogleDriveFeature
from steward.features.lang import LangFeature
from steward.features.layout import LayoutFeature
from steward.features.logs import LogsFeature
from steward.features.pretty_time import PrettyTimeFeature
from steward.features.timezone import TimezoneFeature, http as time_http
from steward.features.translate import http as translate_http, service as translation
from tests.conftest import get_reply_text, invoke, make_context, make_repository


@pytest.mark.parametrize(("feature", "command", "reply"), [
    (LayoutFeature, "/layout ghbdtn", "привет"),
    (LangFeature, "/lang", "Оверрайдов нет"),
    (LogsFeature, "/logs", "Логи не настроены"),
    (GoogleDriveFeature, "/g", "Google Drive не настроен"),
])
async def test_command_entry_and_reply(feature, command, reply, monkeypatch):
    monkeypatch.setattr("steward.features.google_drive.is_available", lambda: False)
    assert await invoke(feature, command, make_repository()) == (reply, True)


async def test_pretty_time_is_one_schedule_per_chat():
    repo = make_repository()
    for _ in range(2):
        await invoke(PrettyTimeFeature, "/pretty_time", repo)
    assert len(repo.db.delayed_actions) == 1
    await invoke(PrettyTimeFeature, "/pretty_time delete", repo)
    assert not repo.db.delayed_actions


@pytest.mark.parametrize(("query", "status", "offset"), [
    ("", 200, "UTC+0"), ("Минск", 200, "UTC+3"), ("+5:30", 200, "UTC+5:30"),
    ("+15", 400, ""), ("Неттакогогорода", 404, ""),
])
async def test_timezone_adapters_share_result(query, status, offset):
    http = await time_http.handle_timezone(SimpleNamespace(query={"query": query}))
    answer, handled = await invoke(TimezoneFeature, f"/timezone {query}", make_repository())
    assert handled and http.status == status
    result = json.loads(http.text)
    if status == 200:
        assert result["label"] in answer
        assert offset in answer and result["offset"] == offset
    else:
        assert result["error"] in answer


async def test_translation_provider_payload_and_both_clients(monkeypatch):
    session = MagicMock()
    session.post.return_value.__aenter__.return_value.json = AsyncMock(return_value={
        "translations": [{"text": "hello", "detectedLanguageCode": "ru"}],
    })
    factory = MagicMock()
    factory.return_value.__aenter__.return_value = session
    monkeypatch.setattr(translation, "ClientSession", factory)
    monkeypatch.setenv("TRANSLATE_KEY_SECRET", "test")
    req = SimpleNamespace(json=AsyncMock(return_value={"text": "привет", "to": "en"}))
    assert json.loads((await translate_http.handle_translate(req)).text) == {"text": "hello", "detectedLanguage": "ru"}
    assert await invoke(translate.TranslateFeature, "/translate en привет", make_repository()) == ("hello", True)
    assert session.post.call_count == 2
    for call in session.post.call_args_list:
        assert call.kwargs["json"] == {"texts": ["привет"], "targetLanguageCode": "en", "sourceLanguageCode": None}


@pytest.mark.parametrize("reply", [True, False])
async def test_translate_photo_caption_preserves_line_breaks(monkeypatch, reply):
    provider = AsyncMock(return_value={"translations": [{"text": "hello"}]})
    monkeypatch.setattr(translate, "request_translation", provider)
    ctx = make_context("translate", "en")
    source = make_context("photo").message if reply else ctx.message
    if reply:
        ctx.message.reply_to_message = source
    source.text = None
    source.photo = source.effective_attachment = (SimpleNamespace(file_id="photo"),)
    source.caption = ("" if reply else "/translate en\n") + "привет\nмир"
    assert await translate.TranslateFeature().chat(ctx)
    assert provider.await_args.args[:3] == ("привет\nмир", None, "en")


async def test_layout_uses_current_comment_over_original_caption():
    ctx = make_context("layout")
    ctx.message.reply_to_message = make_context("photo").message
    ctx.message.reply_to_message.text = None
    ctx.message.reply_to_message.caption = "Исходное сообщение"
    ctx.message.text, ctx.message.caption = None, "/layout ghbdtn  vbh"
    assert await LayoutFeature().chat(ctx)
    assert get_reply_text(ctx.message.reply_text) == "привет  мир"


async def test_exchange_fallback_is_the_same_in_both_clients(monkeypatch):
    session = MagicMock()
    def get(url, params):
        response = MagicMock()
        data = {} if "coinbase" in url else {"price": "2"}
        response.__aenter__.return_value.json = AsyncMock(return_value=data)
        return response
    session.get.side_effect = get
    factory = MagicMock()
    factory.return_value.__aenter__.return_value = session
    monkeypatch.setattr(rates, "ClientSession", factory)
    answer, ok = await invoke(exchange_rates.ExchangeRateFeature, "/exchange 3 USD BTC", make_repository())
    assert ok and "6.0 BTC" in answer
    req = SimpleNamespace(query={"from": "USD", "to": "BTC", "amount": "3"})
    assert json.loads((await exchange_http.handle_exchange(req)).text)["result"] == 6
    assert session.get.call_args.kwargs["params"] == {"symbol": "USDTBTC"}
    assert session.get.call_count == 4


async def test_incident_closed_in_chat_can_be_reopened_on_web(monkeypatch):
    from steward.data.models.incident import Incident
    from steward.features.incident import IncidentFeature, http
    from tests.conftest import CHAT_ID, DEFAULT_USER_ID

    repo = make_repository()
    incident = Incident(1, CHAT_ID, DEFAULT_USER_ID, "incident", 1.0)
    repo.db.incidents.append(incident)
    await invoke(IncidentFeature, "/incident close 1", repo)
    assert incident.closed_by == DEFAULT_USER_ID and incident.closed_at
    req = SimpleNamespace(app={"repository": repo}, match_info={"id": "1"}, json=AsyncMock(return_value={"status": "open"}))
    monkeypatch.setattr(http, "session_user_id", lambda _: 1234)
    assert (await http.handle_incident_update(req)).status == 403
    repo.db.admin_ids.add(1234)
    for _ in range(2):
        assert (await http.handle_incident_update(req)).status == 200
        assert incident.status == "open" and incident.closed_at is None and incident.closed_by is None
    req.json.return_value = {"status": "typo"}
    assert (await http.handle_incident_update(req)).status == 400


async def test_feature_request_updates_and_votes_are_atomic_and_repeatable(monkeypatch):
    from steward.data.models.feature_request import FeatureRequest
    from steward.features.feature_request import http

    repo = make_repository()
    fr = FeatureRequest(1, "request", 42, "user", None, None, None)
    repo.db.feature_requests.append(fr)
    monkeypatch.setattr(http, "session_user_id", lambda _: 42)
    req = SimpleNamespace(app={"repository": repo}, match_info={"id": "1"}, json=AsyncMock())
    for bad in ({"status": "invalid"}, {"status": 1, "priority": 6}, {"status": 1, "priority": None}):
        req.json.return_value = bad
        assert (await http.handle_feature_request_update(req)).status == 400
        assert fr.history == [] and fr.priority == 5
    req.json.return_value = {"status": 1, "priority": 3}
    for _ in range(2):
        assert (await http.handle_feature_request_update(req)).status == 200
        assert len(fr.history) == 1 and fr.priority == 3
    fr.votes = None
    for voted in (True, True, False, False):
        req.json.return_value = {"voted": voted}
        assert (await http.handle_feature_request_vote(req)).status == 200
        assert fr.votes == ({42} if voted else set())


def test_settings_category_changes_reset_its_exceptions_only():
    from steward.data.models.chat_settings import ChatSettings
    from steward.features.settings.service import set_enabled

    settings = ChatSettings(-42, disabled_features={"shazam", "reward"})
    for enabled in (False, True, True, False):
        set_enabled(settings, "transcribe", enabled)
        assert ("transcribe" in settings.enabled_capabilities) is enabled
        assert settings.disabled_features == {"reward"}
    set_enabled(settings, "transcribe", False, "autovideo")
    assert settings.disabled_features == {"reward"}
    set_enabled(settings, "transcribe", True)
    set_enabled(settings, "transcribe", False, "autovideo")
    assert settings.disabled_features == {"autovideo", "reward"}
