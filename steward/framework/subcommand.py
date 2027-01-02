import inspect
import re
from dataclasses import dataclass
from typing import Any, Awaitable, Callable, Pattern, Union

from steward.framework.command_input import CommandInput


_TYPE_CONVERTERS: dict[str, Callable[[str], Any]] = {
    "int": int,
    "float": float,
    "str": lambda s: s,
    "rest": lambda s: s,
}

_PARAM_RE = re.compile(r"^<(?P<name>[A-Za-z_]\w*):(?P<spec>[^>]+)>$")
_LITERAL_RE = re.compile(r"^[\w\-]+$", re.UNICODE)


@dataclass
class _Literal:
    value: str


@dataclass
class _Param:
    name: str
    type_name: str
    converter: Callable[[str], Any]
    rest: bool = False
    options: tuple[str, ...] | None = None


type _Token = Union[_Literal, _Param]


@dataclass
class _PatternSpec:
    tokens: tuple[_Token, ...]
    raw: str

    @property
    def has_rest(self) -> bool:
        return any(isinstance(t, _Param) and t.rest for t in self.tokens)

    @property
    def literal_count(self) -> int:
        return sum(1 for t in self.tokens if isinstance(t, _Literal))

    @property
    def typed_count(self) -> int:
        return sum(1 for t in self.tokens if isinstance(t, _Param) and not t.rest)

    @property
    def specificity(self) -> tuple[int, int, int]:
        return (self.literal_count, self.typed_count, -1 if self.has_rest else 0)


@dataclass
class Subcommand:
    spec: _PatternSpec | None
    regex: Pattern[str] | None
    func: Callable[..., Awaitable[Any]]
    description: str = ""
    admin: bool = False
    chat_admin: bool = False
    catchall: bool = False
    then_wizard: str | None = None
    raw: str = ""
    permission: str | None = None
    self_enforced: bool = False
    comment: bool = False

    def match_command(self, args: str) -> tuple[dict[str, Any], str] | None:
        """Separate typed arguments from an optional free-form comment."""
        args = args.strip()
        if self.regex is not None:
            match = self.regex.fullmatch(args)
            if match is None:
                return None
            return {k: v for k, v in match.groupdict().items() if v is not None}, args

        assert self.spec is not None
        body = args
        if self.comment:
            count = len(self.spec.tokens)
            fields = args.split(maxsplit=count)
            args = " ".join(fields[:count])
            body = fields[count] if len(fields) > count else ""
        ok, parsed = _match_spec(self.spec, args)
        return (parsed, body) if ok else None

    def matches(self, args: str) -> tuple[bool, dict[str, Any]]:
        match = self.match_command(args)
        return (True, match[0]) if match is not None else (False, {})

    @property
    def specificity_key(self) -> tuple[int, int, int, int]:
        if self.regex is not None:
            return (99, 0, 0, 0)
        s = self.spec.specificity
        catchall = -10 if self.catchall else 0
        return (s[0], s[1], -1 if self.comment else s[2], catchall)


def _match_spec(spec: _PatternSpec, raw: str) -> tuple[bool, dict[str, Any]]:
    raw = raw.strip()
    tokens = spec.tokens
    if not tokens:
        return (raw == ""), {}

    words = raw.split(maxsplit=len(tokens) - 1 if spec.has_rest else -1)
    if len(words) != len(tokens):
        return False, {}

    parsed: dict[str, Any] = {}
    for tok, value in zip(tokens, words):
        if isinstance(tok, _Literal):
            if value != tok.value:
                return False, {}
            continue
        if tok.options is not None and value not in tok.options:
            return False, {}
        try:
            parsed[tok.name] = tok.converter(value)
        except (ValueError, TypeError):
            return False, {}
    return True, parsed


def _parse_param_token(token: str) -> _Param:
    m = _PARAM_RE.match(token)
    if not m:
        raise ValueError(f"Invalid subcommand param: {token!r}")
    name = m.group("name")
    spec = m.group("spec").strip()
    if spec.startswith("literal[") and spec.endswith("]"):
        inner = spec[len("literal[") : -1]
        options = tuple(opt.strip() for opt in inner.split("|") if opt.strip())
        if not options:
            raise ValueError(f"Empty literal options in {token!r}")
        return _Param(
            name=name,
            type_name="literal",
            converter=lambda s: s,
            rest=False,
            options=options,
        )
    if spec not in _TYPE_CONVERTERS:
        raise ValueError(f"Unknown subcommand type {spec!r} in {token!r}")
    return _Param(
        name=name,
        type_name=spec,
        converter=_TYPE_CONVERTERS[spec],
        rest=(spec == "rest"),
    )


def parse_pattern(pattern: str) -> _PatternSpec:
    pattern = (pattern or "").strip()
    if pattern == "":
        return _PatternSpec(tokens=(), raw=pattern)
    raw_tokens = pattern.split()
    tokens: list[_Token] = []
    rest_seen = False
    for raw in raw_tokens:
        is_param = raw.startswith("<") and raw.endswith(">")
        if is_param:
            if rest_seen:
                raise ValueError(f"Token after :rest is not allowed: {pattern!r}")
            param = _parse_param_token(raw)
            if param.rest:
                rest_seen = True
            tokens.append(param)
        else:
            if rest_seen:
                raise ValueError(f"Literal {raw!r} after :rest in {pattern!r}")
            if not _LITERAL_RE.match(raw):
                raise ValueError(f"Invalid literal token {raw!r} in {pattern!r}")
            tokens.append(_Literal(value=raw))
    return _PatternSpec(tokens=tuple(tokens), raw=pattern)


def subcommand(
    pattern: "str | Pattern[str]" = "",
    *,
    description: str = "",
    admin: bool = False,
    chat_admin: bool = False,
    catchall: bool = False,
    then_wizard: str | None = None,
    permission: str | None = None,
    self_enforced: bool = False,
    comment: bool = False,
):
    def decorator(func):
        parameters = list(inspect.signature(func).parameters.values())
        if (
            len(parameters) < 3
            or parameters[2].annotation not in (CommandInput, "CommandInput")
            or parameters[2].kind not in (inspect.Parameter.POSITIONAL_ONLY, inspect.Parameter.POSITIONAL_OR_KEYWORD)
            or parameters[2].default is not inspect.Parameter.empty
        ):
            raise TypeError(f"{func.__qualname__} needs (self, ctx, content: CommandInput, ...)")

        regex = pattern if isinstance(pattern, re.Pattern) else None
        spec = None if regex else parse_pattern(pattern)
        if comment and (spec is None or spec.has_rest):
            raise ValueError("comment=True requires a pattern without a regex or :rest")
        names = regex.groupindex if regex else {t.name for t in spec.tokens if isinstance(t, _Param)}
        if parameters[2].name in names:
            raise ValueError("CommandInput cannot also be a parsed argument")
        sub = Subcommand(
            spec=spec,
            regex=regex,
            func=func,
            description=description,
            admin=admin,
            chat_admin=chat_admin,
            catchall=catchall,
            then_wizard=then_wizard,
            raw=regex.pattern if regex else pattern,
            permission=permission,
            self_enforced=self_enforced,
            comment=comment,
        )
        existing = getattr(func, "_feature_subcommands", [])
        existing.append(sub)
        setattr(func, "_feature_subcommands", existing)
        setattr(func, "_feature_marker", "subcommand")
        return func

    return decorator


def sort_subcommands(subs: list[Subcommand]) -> list[Subcommand]:
    return sorted(subs, key=lambda s: s.specificity_key, reverse=True)
