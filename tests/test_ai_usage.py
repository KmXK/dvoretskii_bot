import asyncio
import json
from itertools import count
from types import SimpleNamespace
from unittest.mock import Mock

import httpx
import pytest
from aiohttp.test_utils import TestClient, TestServer

from steward.api.auth import SESSION_COOKIE, make_session_token
from steward.api.server import create_app
from steward.helpers import ai, ai_usage, openai_provider
from steward.metrics import NoopMetricsEngine
from steward.metrics.ai_usage import Ledger, report
from tests.conftest import make_repository
from tests.test_ai_model import completion, mock_responses, streamed


def measured(ttl="30m", **usage):
    call = ai_usage.Call("openai", "gpt-6.3-astra", "agent", 9, ttl=ttl)
    call.response = {"usage": dict({"input_tokens": 12000, "output_tokens": 1000,
                                    "input_tokens_details": {"cached_tokens": 8000, "cache_write_tokens": 3000},
                                    "output_tokens_details": {"reasoning_tokens": 400}}, **usage)}
    return call.observation()


def test_cache_surcharges_reasoning_and_long_context():
    row = measured()
    assert row["tokens"] == 13000 and row["reasoning"] == 400
    assert row["cost"] == pytest.approx((1000*8 + 8000*.4 + 3000*10 + 1000*40) / 1e6)
    assert row["savings"] == pytest.approx((8000*7.6 - 3000*2) / 1e6)
    assert measured("12h")["cost"] == pytest.approx(row["cost"] + .03)
    assert measured(input_tokens=272001)["cost"] == pytest.approx((261001*16 + 8000*.8 + 3000*20 + 1000*60) / 1e6)
    assert measured(input_tokens_details={"cache_write_tokens": 12000})["savings"] == pytest.approx(-.024)
    assert measured(output_tokens=None)["cost"] is None
    assert measured(input_tokens=1)["cost"] is None


@pytest.mark.parametrize("stream", [True, False])
async def test_attempt_per_key_and_no_private_content(monkeypatch, stream):
    rows = []
    monkeypatch.setattr(ai_usage, "_sink", rows.append)
    monkeypatch.setattr(openai_provider, "configured_keys", lambda: ("secret-a", "secret-b"))
    monkeypatch.setattr(openai_provider, "_requests", count())
    monkeypatch.setattr(openai_provider, "_rate_limited_until", {})
    monkeypatch.setattr(openai_provider, "check_limit", lambda *a, **kw: True)
    monkeypatch.delenv("OPENAI_MODEL", raising=False)
    response = httpx.Response(200, json={**completion("private answer").json(), "usage": {
        "input_tokens": 100, "output_tokens": 80, "total_tokens": 180,
        "input_tokens_details": {"cached_tokens": 50}, "output_tokens_details": {"reasoning_tokens": 75}}})
    responses = iter([httpx.Response(429, json={"error": {"message": "secret-a"}}),
                      streamed(response, "private ", "answer") if stream else response])
    mock_responses(monkeypatch, lambda req: next(responses))
    with ai_usage.scope("test", 42, -100):
        parts = openai_provider.openai_parts(1, [("user", "private question")], stream=stream)
        assert "".join([p async for p in parts]) == "private answer"
    assert [(r["outcome"], r["slot"]) for r in rows] == [("429", "1"), ("ok", "2")]
    assert rows[-1]["tokens"] == 180 and rows[-1]["reasoning"] == 75
    assert rows[-1]["chat"] == "-100" and rows[-1]["actor"] == "42"
    assert "private" not in json.dumps(rows) and "secret" not in json.dumps(rows)


async def test_threaded_usage_only_final_chunk_and_context(monkeypatch):
    rows = []
    monkeypatch.setattr(ai_usage, "_sink", rows.append)
    monkeypatch.setattr(ai, "_check_openrouter_limits", lambda uid: None)
    client = Mock()
    monkeypatch.setattr(ai, "_ensure_openrouter_client", lambda: client)
    client.chat.completions.create.side_effect = lambda **kw: iter([
        SimpleNamespace(choices=[SimpleNamespace(delta=SimpleNamespace(content="hi"))], usage=None),
        SimpleNamespace(choices=[], usage={"prompt_tokens": 32, "completion_tokens": 4,
                                          "prompt_tokens_details": {"cached_tokens": 16}, "cost": .002}),
    ])

    async def request(uid):
        with ai_usage.scope("demo", uid, -uid):
            chunks = await ai.make_openrouter_stream(uid, "test", [("user", "secret")])
            assert [v async for v in chunks] == ["hi"]

    await asyncio.gather(request(11), request(22))
    assert sorted((r["actor"], r["chat"]) for r in rows) == [("11", "-11"), ("22", "-22")]
    assert all(r["cost"] == .002 and r["cached"] == 16 and r["tokens"] == 36 for r in rows)


async def test_ledger_privacy_filters_restart_and_admin_access(tmp_path, monkeypatch):
    monkeypatch.setenv("BOT_DATABASE_DIR", str(tmp_path))
    monkeypatch.setenv("TELEGRAM_BOT_TOKEN", "test-token")
    engine = Mock()
    ledger = Ledger(tmp_path, engine)
    assert not report(ledger.path, 7, {})["totals"]
    ledger(measured())
    ledger(dict(measured(), actor="10", chat="-2", cost=None, savings=None))
    ledger(dict(measured(), ts=1))
    ledger.worker.shutdown()
    assert all("actor" not in args.args[1] and "chat" not in args.args[1] for args in engine.inc.call_args_list)
    repo = make_repository()
    repo.db.admin_ids.add(42)
    url = "/api/admin/ai-usage"
    cookies = {SESSION_COOKIE: make_session_token(42)}
    async with TestClient(TestServer(create_app(repo, NoopMetricsEngine()))) as client:
        assert (await client.get(url)).status == 401
        assert (await client.get(url, cookies={SESSION_COOKIE: make_session_token(43)})).status == 403
        assert (await client.get(url + "?days=0", cookies=cookies)).status == 400
        response = await client.get(url + "?days=1", cookies=cookies)
        assert response.status == 200 and response.headers["Cache-Control"] == "no-store"
        data = await response.json()
        assert data["totals"]["calls"] == 2 and data["totals"]["unpriced"] == 1
        assert data["series"][0]["tokens"] == 26000 and data["step"] == 3600
        assert len(data["groups"]["actor"]) == 2
        data = await (await client.get(url + "?chat=-2&actor=10", cookies=cookies)).json()
        assert data["totals"]["cost"] is None and data["totals"]["calls"] == 1
        assert not (await (await client.get(url, params={"actor": "' OR 1=1 --"}, cookies=cookies)).json())["totals"]
        repo.db.admin_ids.clear()
        assert (await client.get(url, cookies=cookies)).status == 403


def test_media_search_and_unknown_rates():
    image = ai_usage.Call("openai", "gpt-image-2.5-sunburst", "image")
    image.response = {"usage": {"input_tokens": 100, "output_tokens": 200,
                                "input_tokens_details": {"text_tokens": 30, "image_tokens": 70}}}
    assert image.observation()["cost"] == pytest.approx(.00671)
    speech = ai_usage.Call("openai", "gpt-transcribe", "transcribe")
    speech.response = {"usage": {"seconds": 30}}
    assert speech.observation()["cost"] == pytest.approx(.00225)
    web = ai_usage.Call("openai", "gpt-6.3-astra", "search")
    web.response = {"usage": {"input_tokens": 100, "output_tokens": 100},
                    "output": [{"type": "web_search_call", "status": "completed"}] * 2}
    assert web.observation()["cost"] == pytest.approx(.0248)
    web.labels["model"] = "unknown"
    assert web.observation()["cost"] is None
