"""Contracts for feature registration, persisted settings, routing and the developer map."""
from unittest.mock import MagicMock

import pytest

from main import get_handlers
from steward.api.server import create_app
from steward.features import catalog, registry
from steward.features.admin_stats import AdminStatsFeature
from steward.features.ban import BanEnforcerFeature
from steward.features.chat_collect import ChatCollectFeature
from steward.features.routing import select_route
from steward.features.silence import SilenceEnforcerFeature
from steward.features.summarize import SummarizeFeature
from steward.framework import Feature
from steward.metrics import NoopMetricsEngine
from tests.conftest import make_context, make_repository
from tools.feature import ROOT, WEB, FeatureMap, module_file


def test_catalog_covers_concrete_feature_classes():
    def descendants(base):
        return {cls for child in base.__subclasses__() for cls in (child, *descendants(child))}
    concrete = {cls for cls in descendants(Feature) if cls.__module__.startswith("steward.features.")
                and not cls.__subclasses__()}
    registered = {registry._resolve(entry) for entry in catalog.ENTRIES}
    assert concrete <= registered
    assert len(registered) == len(catalog.ENTRIES) == len({e.key for e in catalog.ENTRIES})


@pytest.mark.parametrize("with_logs", [False, True])
def test_application_handler_order_and_shared_dependencies(with_logs):
    result = get_handlers("/tmp/bot.log" if with_logs else None)
    entries = [*catalog.MONITORS, *catalog.COMMANDS, *catalog.FALLBACKS, *catalog.APPLICATION]
    assert [type(h) for h in result] == [
        registry._resolve(e) for e in entries if with_logs or e.key != "logs"
    ]
    assert result[-1]._handlers is result and result[-2]._handlers is result


@pytest.mark.parametrize("entry", catalog.ENTRIES, ids=lambda e: e.key)
def test_settings_and_catalog_agree(entry):
    cls = registry._resolve(entry)
    primary = next(e for e in catalog.ENTRIES if e.key == (entry.shares or entry.key))
    assert registry.capability_of(cls) == primary.category
    assert registry.feature_slug(cls) == primary.key
    assert registry.is_always_on(cls) == entry.always_on
    if primary.category:
        assert cls in registry.CAPABILITIES[primary.category]
        assert cls in registry.features_in_group(registry._resolve(primary))
        assert not entry.always_on


def test_settings_order_and_historical_slug():
    from steward.features.transcribe import AutoVideoTranscriptionFeature
    assert registry.feature_slug(AutoVideoTranscriptionFeature) == "autovideo"
    assert AutoVideoTranscriptionFeature in registry.features_in_capability("transcribe")
    assert AutoVideoTranscriptionFeature not in [type(h) for h in registry.all_features()]
    for category in registry.CAPABILITIES:
        primary = [e for e in catalog.ENTRIES if e.category == category]
        assert all(e.menu_order > 0 for e in primary)
        assert len({e.menu_order for e in primary}) == len(primary)
        assert registry.features_in_capability(category) == [
            registry._resolve(e) for e in sorted(primary, key=lambda e: e.menu_order)
        ]


@pytest.mark.parametrize(("command", "reply", "action", "target"), [
    ("agent", False, "chat", AdminStatsFeature),
    ("admin", True, "chat", AdminStatsFeature),
    ("summarize", True, "chat", SummarizeFeature),
    ("summarize", False, "chat", None),
    ("admin", True, "callback", None),
])
@pytest.mark.parametrize("caption", [False, True])
def test_routing_precedence(command, reply, action, target, caption):
    ctx = make_context(command)
    if caption:
        ctx.message.caption, ctx.message.text = ctx.message.text, None
        ctx.message.caption_entities, ctx.message.entities = ctx.message.entities, ()
    ctx.bot.id = 42
    ctx.message.reply_to_message = None
    if reply:
        ctx.message.reply_to_message = MagicMock(chat=ctx.message.chat, text="Статистика Дворецкого\nОтчёт")
        ctx.message.reply_to_message.from_user.id = 42
    handlers = get_handlers(None)
    route = select_route(ctx, action, handlers)
    assert route.allow_session is (target is None)
    if action == "chat" and target is None:
        assert [type(h) for h in route.handlers] == [
            ChatCollectFeature, SilenceEnforcerFeature, BanEnforcerFeature, SummarizeFeature,
        ]
    elif target is None:
        assert route.handlers is handlers
    else:
        assert [type(h) for h in route.handlers] == [SilenceEnforcerFeature, BanEnforcerFeature, target]


def test_catalog_registers_http_routes_and_static_bill_paths_precede_dynamic():
    app = create_app(make_repository(), NoopMetricsEngine())
    endpoints = {(r.method, r.resource.canonical): r.handler for r in app.router.routes()}
    ownership = {handler.__module__ for handler in endpoints.values()}
    for module in catalog.HTTP_MODULES:
        assert module in ownership or module == catalog.WEB_GAMES["blackjack"].http
    assert endpoints["GET", "/ws/blackjack"].__module__ == "steward.blackjack.room_manager"
    assert endpoints["GET", "/api/bills/history"].__name__ == "handle_bills_history"
    ordered = [r.resource.canonical for r in app.router.routes() if r.method == "GET"]
    assert ordered.index("/api/bills/history") < ordered.index("/api/bills/{id}")


@pytest.fixture(scope="module")
def view():
    return FeatureMap()


def test_developer_map_points_to_real_files_for_every_entry(view):
    for entry in catalog.ENTRIES:
        assert view.descriptions[entry.key]
    for key in view.by_key.keys() | catalog.WEB_GAMES.keys():
        assert view.resolve(key) == key
        assert all(module_file(name).is_file() for name in view.modules(key))
        assert all(p.exists() for p in view.tests(key))
        assert all((ROOT / "web/src" / path).exists() for path in WEB.get(key, ()))
    assert view.resolve("/exchange") == "exchangerate"
    with pytest.raises(ValueError):
        view.resolve("no-such-feature")


def test_summarize_check_includes_read_only_report_regression(view):
    paths = {p.name for p in view.tests("summarize")}
    assert {"test_summarize.py", "test_admin_stats_agent.py"} <= paths


def test_every_leaf_feature_in_source_has_an_entry(view):
    """Also catch a new file never imported by the application."""
    import ast
    from collections import defaultdict

    bases = defaultdict(set)
    named_commands = set()
    for path in (ROOT / "steward/features").rglob("*.py"):
        for node in ast.parse(path.read_text()).body:
            if isinstance(node, ast.ClassDef):
                if any(isinstance(n, ast.Assign) and any(isinstance(t, ast.Name) and t.id == "command" for t in n.targets)
                       for n in node.body):
                    named_commands.add(node.name)
                for base in node.bases:
                    if isinstance(base, ast.Name):
                        bases[base.id].add(node.name)
    def leaves(parent):
        children = bases.get(parent)
        if not children:
            return {parent}
        return ({parent} & named_commands) | set().union(*(leaves(child) for child in children))
    assert leaves("Feature") == {e.target.rsplit(".", 1)[1] for e in catalog.ENTRIES}


def test_developer_context_outputs_rules_and_checks(view, capsys):
    key = view.resolve("/announce")
    assert key == "dmall"  # Keep the existing per-chat setting across the command rename.
    view.describe(key)
    output = capsys.readouterr().out
    assert "content: CommandInput" in output
    assert "tests/test_announce.py" in output
    assert "tests/test_command_input.py" in output
    view.describe("belarus")
    output = capsys.readouterr().out
    for expected in ("steward/belarus/http.py", "панорам", "web/src/belarus", "test_belarus.py", "make check FEATURE=belarus"):
        assert expected in output


@pytest.mark.parametrize(("session", "allowed", "outcome", "deactivated"), [
    ("handled", True, "HANDLED", False),
    ("pass", True, "CONTINUE", False),
    ("handled", False, "CONTINUE", True),
    ("other_user", True, "WAIT_FOR_OWNER", False),
    ("absent", True, "CONTINUE", False),
])
async def test_active_dialog_and_foreign_session_take_precedence(monkeypatch, session, allowed, outcome, deactivated):
    from unittest.mock import AsyncMock
    from steward.features import routing

    ctx = make_context("todo")
    handler = MagicMock()
    handler.chat = AsyncMock(return_value=session == "handled")
    monkeypatch.setattr(routing, "try_get_session_handler", lambda _: handler if session in {"handled", "pass"} else None)
    monkeypatch.setattr(routing, "has_active_session_in_chat", lambda _: session == "other_user")
    drop = MagicMock()
    monkeypatch.setattr(routing, "deactivate_session", drop)
    route = routing.select_route(ctx, "chat", [])
    result = await route.dispatch_session(ctx, "chat", 1, -2, lambda *_: allowed)
    assert result.name == outcome
    assert drop.called == deactivated


async def test_shared_login_config_session_and_logout(monkeypatch):
    from aiohttp.test_utils import TestClient, TestServer
    from steward.api import auth_routes

    repo = make_repository()
    monkeypatch.setattr(auth_routes, "validate_login_widget", lambda _: {"id": 15, "first_name": "Test"})
    monkeypatch.setattr(auth_routes, "has_cached_avatar", lambda _: True)
    async with TestClient(TestServer(create_app(repo, NoopMetricsEngine()))) as client:
        assert (await (await client.get("/api/auth/me")).json())["authenticated"] is False
        assert (await client.get("/api/auth/config")).status == 200
        assert (await client.post("/api/auth/widget", json={})).status == 200
        profile = await (await client.get("/api/auth/me")).json()
        assert profile["user_id"] == 15 and profile["first_name"] == "Test"
        assert (await client.post("/api/auth/logout")).status == 200
        assert (await (await client.get("/api/auth/me")).json())["authenticated"] is False


@pytest.mark.parametrize(("has_python", "key", "python_status", "has_uv", "has_npm", "commands"), [
    (True, "summarize", 0, True, True, ["python"]),
    (False, "crypto", 1, False, True, ["docker"]),
    (False, "summarize", 0, True, True, ["uv"]),
    (False, "settings", 0, False, False, ["docker", "docker"]),
    (True, "settings", 0, True, True, ["python", "npm", "node", "npm"]),
])
def test_check_runs_only_the_required_suites(monkeypatch, tmp_path, has_python, key, python_status, has_uv, has_npm, commands):
    from pathlib import Path
    from types import SimpleNamespace
    from tools import feature

    monkeypatch.setattr(feature, "ROOT", tmp_path)
    monkeypatch.setattr(feature, "find_spec", lambda _: has_python)
    monkeypatch.setattr(feature.shutil, "which", lambda tool: {"npm": has_npm, "uv": has_uv}[tool])
    calls = []
    def run(command, **kwargs):
        calls.append("python" if command[0] == feature.sys.executable else command[0])
        return SimpleNamespace(returncode=python_status)
    monkeypatch.setattr(feature.subprocess, "run", run)
    monkeypatch.setattr(feature.subprocess, "call", lambda command, **kw: run(command, **kw).returncode)
    view = SimpleNamespace(tests=lambda _: [Path(tmp_path, "tests")])
    assert feature.check(view, key) == python_status
    assert calls == commands
