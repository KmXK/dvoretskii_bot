"""Opt-in operations for the chat agent. The model supplies only named arguments."""
import inspect
from dataclasses import dataclass
from math import isfinite
from typing import Callable, Literal


DataScope = Literal["public", "chat", "personal", "private"]
_SCOPES = {"public": "общедоступные данные", "chat": "данные текущего чата",
           "personal": "только автор в текущем чате", "private": "только автор в личке"}
_TYPES = {str: "string", int: "integer", float: "number", bool: "boolean"}


@dataclass(frozen=True)
class Tool:
    func: Callable
    signature: inspect.Signature
    confirm: str | Callable | None
    data: DataScope | None
    permission: str | None

    @property
    def name(self):
        return self.func.__name__

    def allowed(self, ctx):
        if self.data == "private" and ctx.chat_id != ctx.user_id:
            return False
        # Tools require an explicit grant even when no role defines this permission yet.
        return (self.permission is None or ctx.repository.is_admin(ctx.user_id)
                or self.permission in ctx.repository.permissions_of(ctx.user_id))

    @property
    def description(self):
        mode = _SCOPES[self.data] if self.data else "действие с подтверждением"
        return f"[{mode}] {inspect.getdoc(self.func)}"

    def describe(self):
        return f"{self.name}{self.signature} {self.description}"

    def parameters(self):
        properties = {}
        for name, param in self.signature.parameters.items():
            kind = _TYPES[param.annotation]
            if param.default is param.empty:
                properties[name] = {"type": kind}
            else:
                properties[name] = {"type": [kind, "null"], "description": f"По умолчанию {param.default!r}"}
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


def tool(*, data: DataScope | None = None, confirm: str | Callable | None = None, permission: str | None = None):
    """Expose an async Feature method. Reads return data, writes require a preview."""
    if (data is None) == (confirm is None) or (data is not None and data not in _SCOPES):
        raise TypeError("Specify one data scope or confirm")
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
                    or p.annotation not in _TYPES
                    or p.name in {"user_id", "chat_id", "ctx", "self", "tool"}):
                raise TypeError(f"Unsupported tool argument: {p}")
        func._feature_tool = Tool(func, inspect.Signature(params[2:]), confirm, data, permission)
        return func

    return decorate
