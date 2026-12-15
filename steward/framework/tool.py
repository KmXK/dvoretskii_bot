"""Opt-in operations for the chat agent. The model supplies only named arguments."""
import inspect
from dataclasses import dataclass
from math import isfinite
from typing import Callable, Literal, get_args, get_origin


_TYPES = {str: "string", int: "integer", float: "number", bool: "boolean"}


def _choices(param):
    return get_args(param.annotation) if get_origin(param.annotation) is Literal else ()


@dataclass(frozen=True)
class Tool:
    func: Callable
    signature: inspect.Signature
    confirm: str | Callable | None
    private: bool
    permission: str | None
    status: str | None

    @property
    def name(self):
        return self.func.__name__

    def allowed(self, ctx):
        if self.private and ctx.chat_id != ctx.user_id:
            return False
        # Tools require an explicit grant even when no role defines this permission yet.
        return (self.permission is None or ctx.repository.is_admin(ctx.user_id)
                or self.permission in ctx.repository.permissions_of(ctx.user_id))

    @property
    def description(self):
        mode = "действие с подтверждением" if self.confirm is not None else "чтение"
        if self.private:
            mode += ", только в личке"
        return f"[{mode}] {inspect.getdoc(self.func)}"

    def describe(self):
        return f"{self.name}{self.signature} {self.description}"

    def parameters(self):
        properties = {}
        for name, param in self.signature.parameters.items():
            choices = _choices(param)
            kind = "string" if choices else _TYPES[param.annotation]
            optional = param.default is not param.empty
            prop = {"type": [kind, "null"] if optional else kind}
            if choices:
                prop["enum"] = [*choices, None] if optional else list(choices)
            if optional:
                prop["description"] = f"По умолчанию {param.default!r}"
            properties[name] = prop
        return properties

    def arguments(self, values: dict) -> dict:
        try:
            bound = self.signature.bind(**values)
        except TypeError as exc:
            raise ValueError(f"Проверь аргументы {self.name}{self.signature}") from exc
        bound.apply_defaults()
        for name, value in bound.arguments.items():
            param = self.signature.parameters[name]
            if value is None and param.default is not param.empty:
                value = bound.arguments[name] = param.default
                if value is None:
                    continue
            if choices := _choices(param):
                if value not in choices:
                    raise ValueError(f"{name}: выбери из {', '.join(choices)}")
                continue
            kind = param.annotation
            if kind is float and type(value) is int:
                try:
                    value = bound.arguments[name] = float(value)
                except OverflowError as exc:
                    raise ValueError(f"{name}: слишком большое число") from exc
            if type(value) is not kind or (kind is float and not isfinite(value)):
                raise ValueError(f"{name}: ожидается {kind.__name__}")
            if kind is str and len(value) > 2000:
                raise ValueError(f"{name}: максимум 2000 символов")
        return bound.arguments

    def preview(self, feature, ctx, args):
        if callable(self.confirm):
            return self.confirm(feature, ctx, **args)
        if self.confirm is not None:
            return self.confirm.format(**args)


def tool(method=None, *, confirm: str | Callable | None = None, private=False,
         permission: str | None = None, status: str | None = None):
    """Expose one read provider or a change that requires a preview."""
    if status is not None and not (isinstance(status, str) and status.strip() and len(status) <= 80):
        raise TypeError("Expected a short status")
    if type(private) is not bool:
        raise TypeError("Expected a boolean private flag")
    if permission is not None and not (isinstance(permission, str) and permission.strip()):
        raise TypeError("Expected a non-empty permission")
    if confirm is not None and not callable(confirm) and not (isinstance(confirm, str) and confirm.strip()):
        raise TypeError("Expected confirmation text or preview function")

    def decorate(func):
        params = list(inspect.signature(func, eval_str=True).parameters.values())
        if not inspect.iscoroutinefunction(func) or not inspect.getdoc(func) or len(params) < 2:
            raise TypeError(f"{func.__qualname__} needs async (self, ctx, ...) and a docstring")
        for p in params[2:]:
            if (p.kind not in (p.POSITIONAL_OR_KEYWORD, p.KEYWORD_ONLY)
                    or (p.annotation not in _TYPES and not _choices(p))
                    or any(type(choice) is not str for choice in _choices(p))
                    or p.name in {"user_id", "chat_id", "ctx", "self", "tool"}):
                raise TypeError(f"Unsupported tool argument: {p}")
        func._feature_tool = Tool(func, inspect.Signature(params[2:]), confirm, private, permission, status)
        return func

    return decorate(method) if method is not None else decorate
