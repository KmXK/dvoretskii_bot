"""One observation per provider attempt. No prompts, responses or credentials."""
import logging
import math
import re
from contextlib import contextmanager
from contextvars import ContextVar
from time import monotonic, time

logger = logging.getLogger(__name__)
_actor = ContextVar("ai_actor", default=(None, None, "background"))
_sink = None


def install(sink):
    global _sink
    _sink = sink


@contextmanager
def scope(feature, user=None, chat=None):
    uid, cid, _ = _actor.get()
    token = _actor.set((user if user is not None else uid, chat if chat is not None else cid, feature))
    try:
        yield
    finally:
        _actor.reset(token)


def field(obj, *names):
    for name in names:
        value = obj.get(name) if isinstance(obj, dict) else getattr(obj, name, None)
        if value is not None:
            return value


def number(value):
    try:
        n = float(value)
        if math.isfinite(n) and 0 <= n < 1e15:
            return n
    except (ValueError, TypeError, OverflowError):
        pass
    return None


def count(obj, *names):
    return int(number(field(obj, *names)) or 0)


# USD / million tokens, Standard. https://developers.openai.com/api/docs/pricing
# Input, cached input, output. Snapshot suffixes share the base model's price.
COST_PARTS = ("input_usd", "read_usd", "write_usd", "output_usd", "search_usd")
PRICES = {
    "gpt-6.2-astra": (8, .40, 40),
    "gpt-6.3-astra": (8, .40, 40),
    "gpt-6.2-sol": (2, .10, 10),
    "gpt-6.1-terra": (1, .05, 5),
    "gpt-6-luna": (.10, .01, .50),
}


def price(row, usage, complete):
    """Return USD and signed savings relative to uncached input. Unknown is NULL."""
    if row["provider"] == "openrouter":
        return number(field(usage, "cost")), None
    if row["provider"] != "openai":
        return None, None
    model = re.sub(r"-\d{4}-\d{2}-\d{2}$", "", row["model"])
    if model == "gpt-transcribe" and row["seconds"]:
        return row["seconds"] * .0045 / 60, None
    i, o, read, write = (row[k] for k in ("input", "output", "cached", "written"))
    if not complete or read + write > i:
        return None, None
    if model in {"gpt-image-2.5-sunburst", "gpt-image-2.6-sunburst", "gpt-image-2.6-flare"}:
        image = row["image_input"]
        if read or write or image + row["text_input"] != i:
            return None, None
        return (image * 8 + (i - image) * 5 + o * 30) / 1e6, None
    if model not in PRICES or row["audio_input"]:
        return None, None
    regular, cached, output = PRICES[model]
    if i > 272_000:
        regular, cached, output = regular * 2, cached * 2, output * 1.5
    surcharge = 1.5 if row["ttl"] == "12h" else .25
    savings = (read * (regular - cached) - write * regular * surcharge) / 1e6
    row.update(input_usd=(i - read - write) * regular / 1e6, read_usd=read * cached / 1e6,
               write_usd=write * regular * (1 + surcharge) / 1e6, output_usd=o * output / 1e6,
               search_usd=row["searches"] * .01)
    return sum(row[k] for k in COST_PARTS), savings


class Call:
    """Capture context on the event loop, even if a worker thread finishes the stream."""

    def __init__(self, provider, model, operation, user=None, *, ttl="", slot=0):
        uid, chat, feature = _actor.get()
        self.labels = dict(provider=provider, model=model, operation=operation, feature=feature,
                           actor=str(uid or user or "system"), chat=str(chat or "unknown"),
                           slot=str(slot or "—"), ttl=ttl or "—")
        self.start = monotonic()
        self.response = None
        self.finished = False

    def __enter__(self):
        return self

    def __exit__(self, kind, error, tb):
        self.finish(error)

    def finish(self, error=None):
        if self.finished or _sink is None:
            return
        self.finished = True
        try:
            _sink(self.observation(error))
        except Exception as exc:
            logger.warning("AI accounting failed (%s)", type(exc).__name__)

    def observation(self, error=None):
        response = self.response
        usage = field(response, "usage")
        inputs = field(usage, "input_tokens_details", "prompt_tokens_details", "input_token_details")
        outputs = field(usage, "output_tokens_details", "completion_tokens_details")
        i = number(field(usage, "input_tokens", "prompt_tokens", "inputTextTokens"))
        o = number(field(usage, "output_tokens", "completion_tokens", "completionTokens"))
        status = field(response, "status")
        if status in ("failed", "incomplete", "cancelled"):
            outcome = status
        elif error and not isinstance(error, GeneratorExit):
            code = getattr(error, "status_code", None)
            outcome = str(code) if isinstance(code, int) else "error"
        else:
            outcome = "ok" if response is not None else "unknown"
        row = dict(self.labels, ts=int(time()), elapsed=monotonic() - self.start, outcome=outcome,
                   input=int(i or 0), output=int(o or 0),
                   cached=count(inputs, "cached_tokens") or count(usage, "prompt_cache_hit_tokens"),
                   written=count(inputs, "cache_write_tokens", "cache_creation_input_tokens"),
                   reasoning=count(outputs, "reasoning_tokens") or count(field(usage, "completionTokensDetails"), "reasoningTokens"),
                   image_input=count(inputs, "image_tokens"), text_input=count(inputs, "text_tokens"),
                   audio_input=count(inputs, "audio_tokens"), audio_output=count(outputs, "audio_tokens"),
                   seconds=number(field(usage, "seconds")) or number(field(response, "duration")) or 0,
                   searches=sum(field(item, "type") == "web_search_call" and field(item, "status") == "completed"
                                for item in (field(response, "output") or [])),
                   tool_calls=sum(field(item, "type") == "function_call" for item in (field(response, "output") or [])))
        actual = field(response, "model")
        if row["provider"] == "openrouter" and isinstance(actual, str) and actual:
            row["model"] = actual[:128]
        row["tokens"] = count(usage, "total_tokens", "totalTokens") or row["input"] + row["output"]
        row["measured"] = int(i is not None and o is not None or row["tokens"] > 0)
        row.update(dict.fromkeys(COST_PARTS))
        row["cost"], row["savings"] = price(row, usage, i is not None and o is not None)
        return row
