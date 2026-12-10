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
    repo = make_repository()
    repo.db.admin_ids.add(42)
    async with TestClient(TestServer(create_app(repo, NoopMetricsEngine()))) as client:
        yield client, repo


async def test_admin_session_and_paired_device(logs_api):
    client, repo = logs_api
    web_log.LOG_PATH.write_text("first\nsecond\nthird\n")
    url = "/api/admin/logs?limit=2"
    cookies = {SESSION_COOKIE: make_session_token(42)}
    start = await client.post("/api/watch/pair/start", cookies=cookies)
    code = (await start.json())["code"]
    claim = await client.post("/api/watch/pair/claim", json={"code": code, "device_name": "Codex"})
    assert claim.status == 201
    device = await claim.json()
    reader = {"Authorization": f"Bearer {device['token']}"}
    assert (await client.get(url)).status == 401
    assert (await client.get(url, headers={"Authorization": "Bearer wrong"})).status == 401
    assert (await client.get(url, cookies={SESSION_COOKIE: make_session_token(123)})).status == 403
    for credentials in ({"cookies": cookies}, {"headers": reader}):
        response = await client.get(url, **credentials)
        assert response.status == 200 and await response.text() == "second\nthird\n"
        assert response.content_type == "text/plain"
        assert response.headers["Cache-Control"] == "no-store"
    repo.db.admin_ids.clear()
    assert (await client.get(url, headers=reader)).status == 403
    repo.db.admin_ids.add(42)
    assert (await client.delete(f"/api/watch/devices/{device['device']['id']}", cookies=cookies)).status == 200
    assert (await client.get(url, headers=reader)).status == 401


async def test_admin_log_limit_and_unavailable_file(logs_api):
    client, _ = logs_api
    cookies = {SESSION_COOKIE: make_session_token(42)}
    for value in ("0", "-1", "501", "abc"):
        assert (await client.get("/api/admin/logs", params={"limit": value}, cookies=cookies)).status == 400
    assert (await client.get("/api/admin/logs", cookies=cookies)).status == 503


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


def test_container_log_packets_route_and_rotate(tmp_path, monkeypatch):
    from unittest.mock import Mock

    from steward.logging import container_logs

    def packet(service, message):
        return f"<30>1 2026-12-10T15:40:00.381941+03:00 host {service} 733 {service} - {message}\n".encode()

    monkeypatch.setattr(container_logs, "LOG_DIRECTORY", tmp_path)
    monkeypatch.setattr(container_logs, "_FILE_SIZE", 210)
    receiver = Mock()
    receiver.recv.side_effect = [
        b"", packet("foreign", "untrusted"), packet("bot", "first"),
        packet("bot", "Bearer test-secret-token"),
        packet("caddy", "server started"), StopIteration,
    ]
    with pytest.raises(StopIteration):
        container_logs.receive_logs(receiver, tmp_path)

    assert (tmp_path / "bot.jsonl.1").exists()
    assert not (tmp_path / "foreign.jsonl").exists()
    assert [entry["message"] for entry in container_logs.read_events("bot", 2)] == ["first", "Bearer <скрыто>"]
    latest = container_logs.read_events("caddy", 1)
    assert latest[0]["timestamp"] == "2026-12-10T12:40:00.381941+00:00"
    assert latest[0]["message"] == "server started"


async def test_container_events_api_scope_and_legacy_fallback(logs_api, tmp_path, monkeypatch):
    import json

    from steward.logging import container_logs

    client, repo = logs_api
    monkeypatch.setattr(container_logs, "LOG_DIRECTORY", tmp_path)
    web_log.LOG_PATH.write_text("2026-12-10 12:00:00,000 [bot] INFO legacy\n", encoding="utf-8")
    (tmp_path / "caddy.jsonl").write_text(json.dumps({
        "id": "test", "timestamp": "2026-12-10T12:00:01.000000+00:00",
        "container": "caddy", "message": "started",
    }) + "\n", encoding="utf-8")
    url = "/api/admin/logs?format=json"
    assert (await client.get(url)).status == 401
    assert (await client.get(url, cookies={SESSION_COOKIE: make_session_token(123)})).status == 403
    cookies = {SESSION_COOKIE: make_session_token(42)}
    assert (await client.get(url, cookies=cookies, params={"format": "json", "container": "../caddy"})).status == 400
    reply = await client.get(url, cookies=cookies, params={"format": "json", "container": "caddy"})
    assert reply.headers["Cache-Control"] == "no-store"
    data = await reply.json()
    assert set(data["containers"]) == set(container_logs.SERVICES)
    assert [record["container"] for record in data["events"]] == ["caddy"]
    plain = await client.get("/api/admin/logs?container=caddy", cookies=cookies)
    assert plain.content_type == "text/plain" and "[caddy] started" in await plain.text()
    response = await client.get(url, cookies=cookies)
    assert [record["container"] for record in (await response.json())["events"]] == ["bot", "caddy"]
    repo.db.admin_ids.clear()
    assert (await client.get(url, cookies=cookies)).status == 403
