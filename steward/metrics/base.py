from abc import ABC, abstractmethod
from dataclasses import dataclass

Labels = dict[str, str]


class MetricQueryError(RuntimeError):
    pass


@dataclass
class MetricSample:
    labels: dict[str, str]
    value: float


@dataclass
class MetricSeries:
    labels: dict[str, str]
    points: list[tuple[float, float]]


class MetricsEngine(ABC):
    @abstractmethod
    def inc(self, name: str, labels: Labels, value: float = 1) -> None: ...

    @abstractmethod
    def set(self, name: str, labels: Labels, value: float) -> None: ...

    @abstractmethod
    def observe(self, name: str, labels: Labels, value: float) -> None: ...

    @abstractmethod
    def start_server(self, port: int) -> None: ...

    @abstractmethod
    async def query(self, promql: str, *, strict: bool = False) -> list[MetricSample]: ...

    async def metric_names(self) -> list[str]:
        raise MetricQueryError("Metrics catalog is unavailable")

    async def metric_labels(self, metric: str) -> list[str]:
        raise MetricQueryError("Metrics catalog is unavailable")

    @abstractmethod
    async def query_range(
        self,
        promql: str,
        start: float,
        end: float,
        step: float,
        *,
        strict: bool = False,
    ) -> list[MetricSeries]: ...


class ContextMetrics:
    def __init__(self, engine: MetricsEngine, labels: Labels):
        self._engine = engine
        self._labels = labels

    def inc(self, name: str, labels: Labels | None = None, value: float = 1) -> None:
        self._engine.inc(name, {**self._labels, **(labels or {})}, value)

    def set(self, name: str, value: float, labels: Labels | None = None) -> None:
        self._engine.set(name, {**self._labels, **(labels or {})}, value)

    def observe(self, name: str, value: float, labels: Labels | None = None) -> None:
        self._engine.observe(name, {**self._labels, **(labels or {})}, value)

    async def query(self, promql: str, *, strict: bool = False) -> list[MetricSample]:
        return await self._engine.query(promql, strict=strict)

    async def metric_names(self) -> list[str]:
        return await self._engine.metric_names()

    async def metric_labels(self, metric: str) -> list[str]:
        return await self._engine.metric_labels(metric)

    async def query_range(
        self,
        promql: str,
        start: float,
        end: float,
        step: float,
        *,
        strict: bool = False,
    ) -> list[MetricSeries]:
        return await self._engine.query_range(promql, start, end, step, strict=strict)


def first_value(samples: list[MetricSample]) -> int:
    return int(samples[0].value) if samples and samples[0].value else 0
