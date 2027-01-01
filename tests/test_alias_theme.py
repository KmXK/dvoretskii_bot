"""Run paid checks explicitly with ALIAS_LIVE_OPENAI=1 and OPENAI_API_KEY."""
import logging
import os
from time import monotonic
from unittest.mock import AsyncMock

import pytest
from aiohttp import web
from aiohttp.test_utils import TestClient, TestServer

from steward.alias_game.game import pack_from
from steward.alias_game.http import register_routes
from steward.api.auth import SESSION_COOKIE, auth_middleware, make_session_token
from steward.helpers import ai


@pytest.fixture
async def client(monkeypatch):
    monkeypatch.setenv("TELEGRAM_BOT_TOKEN", "alias-tests")
    monkeypatch.setenv("DOMAIN", "localhost")
    app = web.Application(middlewares=[auth_middleware])
    register_routes(app)
    async with TestClient(TestServer(app)) as session:
        session.session.headers["Cookie"] = f"{SESSION_COOKIE}={make_session_token(1001)}"
        yield session


@pytest.mark.parametrize("answers", [
    ["обрыв [", '["Ёлка", "елка"]', '["ЕЛКА"]'],
    [TimeoutError()],
])
async def test_theme_failure_never_returns_partial_pack(client, monkeypatch, answers):
    query = AsyncMock(side_effect=answers)
    monkeypatch.setattr(ai, "make_text_query", query)
    response = await client.post("/api/alias/theme", json={"topic": "Город", "count": 5})
    assert response.status == 502
    assert set(await response.json()) == {"error"}
    assert query.await_count == len(answers)
    assert all(call.kwargs["web_search"] for call in query.await_args_list)


@pytest.mark.skipif(os.getenv("ALIAS_LIVE_OPENAI") != "1", reason="Paid OpenAI check")
@pytest.mark.parametrize("count", [100, 300])
async def test_live_openai_theme(client, monkeypatch, count):
    if not os.getenv("OPENAI_API_KEY"):
        pytest.fail("Set OPENAI_API_KEY for the live test")
    query = AsyncMock(wraps=ai.make_text_query)
    monkeypatch.setattr(ai, "make_text_query", query)
    start = monotonic()
    cards = []
    for _ in range((count + 99) // 100 + 2):
        response = await client.post("/api/alias/theme", json={
            "topic": "Названия аниме", "count": count, "batch": True, "previous": cards,
        })
        print(f"HTTP {response.status}, {query.await_count} calls, {monotonic()-start:.1f}s", flush=True)
        assert response.status == 200
        cards = (await response.json())["cards"]
        print(len(cards), cards[-5:], flush=True)
        if len(cards) == count:
            break
    assert len(cards) == count
    pack_from({"title": "Названия аниме", "words": cards})


async def test_batch_keeps_previous_and_excludes_duplicates(client, monkeypatch, caplog):
    caplog.set_level(logging.INFO, logger="steward.party.themes")
    query = AsyncMock(return_value='["Елка", "Кафе", "Кафе", "А, Б"]')
    monkeypatch.setattr(ai, "make_text_query", query)
    response = await client.post("/api/alias/theme", json={
        "topic": "Город", "count": 300, "batch": True, "search": False, "generation": "12-34", "previous": ["Ёлка"],
    })
    assert await response.json() == {"cards": ["Ёлка", "Кафе"]}
    assert "generation=12-34 attempt=1 received=4 added=1" in caplog.text
    assert "duplicates=2 invalid=1 surplus=0 collected=2 target=300" in caplog.text
    assert "Город" not in caplog.text and "Кафе" not in caplog.text
    assert query.await_args.kwargs["web_search"] is True
    assert query.await_args.kwargs["reasoning_effort"] == "low"
    assert "Ёлка" in query.await_args.args[2][0][1]
    query.return_value = '["Елка"]'
    response = await client.post("/api/alias/theme", json={
        "topic": "Город", "batch": True, "previous": ["Ёлка"],
    })
    assert response.status == 502
    assert "нет новых" in (await response.json())["error"]
