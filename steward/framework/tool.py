"""Opt-in operations for the chat agent. The model supplies only named arguments."""
import inspect
from dataclasses import dataclass
from math import isfinite
from typing import Callable


@dataclass(frozen=True)
class Tool:
    func: Callable
    signature: inspect.Signature
    confirm: str | Callable | None
    private: bool
    permission: str | None

    @property
    def name(self):
        return self.func.__name__

    def describe(self):
        mode = "с подтверждением" if self.confirm is not None else "чтение"
        return f"{self.name}{self.signature} [{mode}] — {inspect.getdoc(self.func)}"

    def arguments(self, values: dict) -> dict:
        try:
            bound = self.signature.bind(**values)
        except TypeError as exc:
            raise ValueError(f"Проверь аргументы {self.name}{self.signature}") from exc
        bound.apply_defaults()
        for name, value in bound.arguments.items():
            kind = self.signature.parameters[name].annotation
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


def tool(*, confirm: str | Callable | None = None, private=False, permission: str | None = None):
    """Expose an async Feature method. Reads return data, writes require a preview."""
    def decorate(func):
        params = list(inspect.signature(func, eval_str=True).parameters.values())
        if not inspect.iscoroutinefunction(func) or not inspect.getdoc(func) or len(params) < 2:
            raise TypeError(f"{func.__qualname__} needs async (self, ctx, ...) and a docstring")
        for p in params[2:]:
            if (p.kind not in (p.POSITIONAL_OR_KEYWORD, p.KEYWORD_ONLY)
                    or p.annotation not in (str, int, float, bool)
                    or p.name in {"user_id", "chat_id", "ctx", "self", "tool"}):
                raise TypeError(f"Unsupported tool argument: {p}")
        func._feature_tool = Tool(func, inspect.Signature(params[2:]), confirm, private, permission)
        return func

    return decorate
