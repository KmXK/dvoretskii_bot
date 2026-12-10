import hashlib
import logging

import pytest
from aiohttp.test_utils import TestClient, TestServer

from steward.api.auth import SESSION_COOKIE, make_session_token
from steward.api.server import create_app
from steward.logging import web_log
from steward.metrics import NoopMetricsEngine
from tests.conftest import make_repository


@pytest.fixture
async def logs_api(tmp_path, monkeypatch):
    monkeypatch.setattr(web_log, "LOG_PATH", tmp_path / "bot.log")
    monkeypatch.setenv("TELEGRAM_BOT_TOKEN", "test-bot-token")
    monkeypatch.setenv("LOGS_READER_ADMIN_ID", "42")
    monkeypatch.setenv("LOGS_READER_TOKEN_SHA256", hashlib.sha256(b"agent-key").hexdigest())
    repo = make_repository()
    repo.db.admin_ids.add(42)
    async with TestClient(TestServer(create_app(repo, NoopMetricsEngine()))) as client:
        yield client, repo


async def test_admin_session_and_scoped_reader(logs_api):
    client, repo = logs_api
    web_log.LOG_PATH.write_text("first\nsecond\nthird\n")
    url = "/api/admin/logs?limit=2"
    reader = {"Authorization": "Bearer agent-key"}
    assert (await client.get(url)).status == 401
    assert (await client.get(url, headers={"Authorization": "Bearer wrong"})).status == 401
    assert (await client.get(url, cookies={SESSION_COOKIE: make_session_token(123)})).status == 403
    for credentials in ({"cookies": {SESSION_COOKIE: make_session_token(42)}}, {"headers": reader}):
        response = await client.get(url, **credentials)
        assert response.status == 200 and await response.text() == "second\nthird\n"
        assert response.content_type == "text/plain"
        assert response.headers["Cache-Control"] == "no-store"
    assert (await client.get("/api/todos", headers=reader)).status == 401
    repo.db.admin_ids.clear()
    assert (await client.get(url, headers=reader)).status == 403


async def test_reader_configuration_and_limits(logs_api, monkeypatch):
    client, _ = logs_api
    reader = {"Authorization": "Bearer agent-key"}
    for value in ("0", "-1", "501", "abc"):
        assert (await client.get("/api/admin/logs", params={"limit": value}, headers=reader)).status == 400
    assert (await client.get("/api/admin/logs", headers=reader)).status == 503
    monkeypatch.delenv("LOGS_READER_ADMIN_ID")
    assert (await client.get("/api/admin/logs", headers=reader)).status == 401


def test_log_rotation_and_token_redaction(tmp_path, monkeypatch):
    monkeypatch.setattr(web_log, "LOG_PATH", tmp_path / "logs" / "bot.log")
    root = logging.getLogger()
    existing = root.handlers.copy()
    try:
        web_log.enable_web_log("secret-token")
        handler, = set(root.handlers) - set(existing)
        logging.warning("first request %s", "secret-token")
        handler.doRollover()
        logging.warning("вторая запись")
        text = web_log.read_tail(100)
        assert "first request <censored token>" in text and "secret-token" not in text
        assert text.endswith("вторая запись\n")
        assert "first request" not in web_log.read_tail(1)
    finally:
        for handler in set(root.handlers) - set(existing):
            root.removeHandler(handler)
            handler.close()


def test_log_tail_bounds_reads_and_returns_complete_lines(tmp_path, monkeypatch):
    path = tmp_path / "bot.log"
    monkeypatch.setattr(web_log, "LOG_PATH", path)
    monkeypatch.setattr(web_log, "TAIL_BYTES", 32)
    path.write_text("я" * 100 + "\nпоследняя\n")
    assert web_log.read_tail(500) == "последняя\n"
    path.write_text("before\n" + "x" * 31 + "\n")
    assert web_log.read_tail(500) == "x" * 31 + "\n"
