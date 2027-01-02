"""Find feature entry points and run their production-entry and regression tests."""
import argparse
import ast
import os
from importlib.util import find_spec
import shutil
from pathlib import Path
import subprocess
import sys

from steward.features.catalog import ENTRIES, STAGES, WEB, WEB_GAMES

ROOT = Path(__file__).resolve().parents[1]
# Dependencies spanning feature boundaries that a direct Python import cannot express.
NEIGHBORS = {
    "adminstats": ("summarize", "airouterhandler"),
    "summarize": ("adminstats",),
    "airouterhandler": ("adminstats", "ai", "remind"),
    "transcribe": ("voicevideo", "cursemetric"),
    "download": ("autovideo",),
    "settings": ("autovideo",),
    "bills": ("reward",),
}
# Test modules exercising an adapter indirectly through Telegram, HTTP or a worker.
EXTRA_CHECKS = {
    "adminstats": ("agent_analytics", "admin_stats_agent"),
    "airouterhandler": ("ai_router", "feature_tools", "lookup_tools", "chat_data_tools", "ai_model"),
    "ai": ("ai_clients", "ai_usage", "thinking", "tg_streaming"),
    "bills": ("bill_*", "bills_*"), "download": ("download_*", "inline_*", "*_download", "tiktok_quality"),
    "voicevideo": ("voice_video_*", "transcription_*"), "transcribe": ("transcri*",),
    "crypto": ("crypto",), "tennis": ("*tennis*", "padel_engine"),
    "boardgames": ("boardgames", "game_rooms", "room_invitations"), "poker": ("poker_engine", "game_rooms", "room_invitations"),
    "settings": ("*_settings",), "watch": ("watch_pairing",),
    "fuck": ("fuck_*",), "belarus": ("belarus*",), "subscribe": ("tiktok_subscription",),
    "remind": ("remind*",), "curse": ("curse_*",), "stats": ("agent_analytics",),
}


def is_tool(decorator):
    name = decorator.func if isinstance(decorator, ast.Call) else decorator
    return isinstance(name, ast.Name) and name.id == "tool"


def module_file(module):
    path = ROOT.joinpath(*module.split("."))
    return path / "__init__.py" if path.is_dir() else path.with_suffix(".py")


def imports(tree):
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            yield from (alias.name for alias in node.names)
        elif isinstance(node, ast.ImportFrom) and node.module:
            yield node.module
            yield from (node.module + "." + alias.name for alias in node.names)


class FeatureMap:
    def __init__(self):
        self.by_key = {entry.key: entry for entry in ENTRIES}
        self.aliases = {}
        self.tools = {}
        self.commands = set()
        self.descriptions = {key: game.description for key, game in WEB_GAMES.items()}
        for entry in ENTRIES:
            module, _, name = entry.target.rpartition(".")
            tree = ast.parse(module_file("steward.features." + module).read_text())
            cls = next(node for node in tree.body if isinstance(node, ast.ClassDef) and node.name == name)
            self.tools[entry.key] = [
                node.name for node in cls.body if isinstance(node, ast.AsyncFunctionDef)
                and any(map(is_tool, node.decorator_list))
            ]
            attrs = {t.id: n.value.value for n in cls.body if isinstance(n, ast.Assign)
                     and isinstance(n.value, ast.Constant) for t in n.targets if isinstance(t, ast.Name)}
            self.descriptions[entry.key] = attrs.get("description") or ast.get_docstring(cls) or ast.get_docstring(tree) or ""
            if attrs.get("command"):
                self.commands.add(entry.key)
            for alias in (module.rsplit(".", 1)[-1], attrs.get("command"), name):
                if alias:
                    self.aliases.setdefault(alias.lower(), entry.key)
        self.test_imports = {p: set(imports(ast.parse(p.read_text()))) for p in (ROOT / "tests").glob("test_*.py")}

    def resolve(self, feature):
        key = feature.lower().lstrip("/")
        if key in self.by_key or key in WEB_GAMES:
            return key
        if key in self.aliases:
            return self.aliases[key]
        raise ValueError(f"Неизвестная фича {feature!r}. Доступны: {', '.join(sorted(self.by_key.keys() | WEB_GAMES.keys()))}")

    def modules(self, key):
        if key in WEB_GAMES:
            module = WEB_GAMES[key].http
            return [module, module.rsplit(".", 1)[0]]
        entry = self.by_key[key]
        modules = ["steward.features." + entry.target.rsplit(".", 1)[0]]
        if entry.http:
            modules.append(entry.http)
            if not entry.http.startswith("steward.features."):
                modules.append(entry.http.rsplit(".", 1)[0])
        return modules

    def tests(self, key):
        entry = self.by_key.get(key)
        owner = entry.shares if entry and entry.shares else key
        keys = {key, owner, *NEIGHBORS.get(owner, ())}
        keys.update(entry.key for entry in ENTRIES if entry.shares == owner)
        modules = {module for k in keys for module in self.modules(k)}
        selected = {p for p, names in self.test_imports.items()
                    if any(n == m or n.startswith(m + ".") for n in names for m in modules)}
        for k in keys:
            for pattern in EXTRA_CHECKS.get(k, ()):
                selected.update((ROOT / "tests").glob("test_" + pattern + ".py"))
        if not selected:
            # Unknown or currently indirect coverage: use the full suite.
            return [ROOT / "tests"]
        if key in self.commands:
            selected.add(ROOT / "tests/test_command_input.py")
        if entry and entry.http:
            selected.add(ROOT / "tests/test_feature_http.py")
        if self.tools.get(key):
            selected.add(ROOT / "tests/test_feature_tools.py")
        selected.update(ROOT / "tests" / f for f in ("test_feature_catalog.py", "test_startup.py", "test_no_raw_telegram_in_features.py"))
        return sorted(selected)

    def describe(self, key):
        print(f"{key} — {self.descriptions[key]}")
        if key in self.commands:
            print("@subcommand принимает (self, ctx, content: CommandInput, ...). "
                  "Проверь команду в подписи, ответ на вложение и оба источника вместе. См. FEATURES.md.")
        if tools := self.tools.get(key):
            print("Инструменты агента —", ", ".join(tools))
        modules = self.modules(key)
        paths = {module_file(module) for module in modules}
        for path in sorted(paths):
            print("  ", path.relative_to(ROOT))
        related = set()
        domains = tuple(name.rsplit(".", 1)[0] + "." for name in modules if name.endswith(".http"))
        for path in paths:
            names = imports(ast.parse(path.read_text()))
            for name in names:
                if not name.startswith(("steward.helpers.", "steward.data.models.", "steward.delayed_action.",
                                        "steward.features.", "steward.party.", *domains)):
                    continue
                candidate = module_file(name)
                if candidate.is_file() and candidate not in paths:
                    related.add(candidate)
        if related:
            print("Правила, модели и интеграции:")
            print("  ", ", ".join(str(p.relative_to(ROOT)) for p in sorted(related)))
        if key in self.by_key:
            entry = self.by_key[key]
            primary = self.by_key[entry.shares] if entry.shares else entry
            stage = next(stage for stage, group in STAGES.items() if entry in group)
            print(f"Диспетчер: {stage}. Группа настроек: {primary.category or 'служебная'}.")
        for path in WEB.get(key, ()):
            print("  ", "web/src/" + path)
        directories = {p.parent for p in paths}
        if any(path.parent == ROOT / "steward/party" for path in related):
            directories.add(ROOT / "steward/party")
        for directory in sorted(directories):
            notes = directory / "DEVELOPMENT.md"
            if notes.is_file():
                print(notes.read_text().strip())
        print("Проверки:", " ".join(str(p.relative_to(ROOT)) for p in self.tests(key)))
        if key in WEB:
            print("Веб: тесты Node и сборка Vite.")
        print(f"make check FEATURE={key}")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("context", "check"))
    parser.add_argument("feature", nargs="?")
    args = parser.parse_args()
    view = FeatureMap()
    if not args.feature:
        if args.action == "check":
            parser.error("Укажи FEATURE или запусти make test для всего проекта")
        print("Фичи:", ", ".join(sorted(view.by_key.keys() | WEB_GAMES.keys())))
        return 0
    try:
        key = view.resolve(args.feature)
    except ValueError as exc:
        parser.error(str(exc))
    if args.action == "context":
        view.describe(key)
        return 0
    return check(view, key)


def check(view, key):
    tests = [str(p.relative_to(ROOT)) for p in view.tests(key)]
    env = os.environ.copy()
    env.setdefault("TELEGRAM_BOT_TOKEN", "1234567890:test")
    pytest_args = ["-m", "pytest", "--tb=short", *tests]
    if all(find_spec(module) for module in ("pytest", "telegram", "telethon", "tdjson")):
        command = [sys.executable, *pytest_args]
    elif shutil.which("uv"):
        command = ["uv", "run", "--no-project", "--python", "3.12", "--with-requirements",
                   "requirements-test.txt", "python", *pytest_args]
    else:
        command = ["docker", "compose", "-f", "docker-compose.test.yml", "--profile", "test",
                   "run", "--build", "--rm", "test", "python", *pytest_args]
    result = subprocess.run(command, cwd=ROOT, env=env)
    if result.returncode or key not in WEB:
        return result.returncode
    if not shutil.which("npm"):
        return subprocess.call(["docker", "build", "--target", "web-check", "-f", "web/Dockerfile.vm", "."], cwd=ROOT)
    web = ROOT / "web"
    if not (web / "node_modules").is_dir():
        subprocess.run(["npm", "ci"], cwd=web, check=True)
    subprocess.run(["node", "--test"], cwd=web, check=True)
    return subprocess.call(["npm", "run", "build"], cwd=web)


if __name__ == "__main__":
    sys.exit(main())
