import json
import logging
from time import time

import aiohttp
from prometheus_client import Counter, Gauge, Histogram, REGISTRY, start_http_server

from steward.metrics.base import (
    Labels,
    MetricQueryError,
    MetricSample,
    MetricSeries,
    MetricsEngine,
)

logger = logging.getLogger(__name__)

_HISTOGRAM_BUCKETS = {
    "bot_ai_request_seconds": (.25, .5, 1, 2, 5, 10, 20, 30, 60, 90, 120, 180, 300),
    "tennis_point_interval_seconds": (1, 2, 3, 5, 8, 12, 20, 30, 45, 60, 120, 300),
}


class PrometheusMetricsEngine(MetricsEngine):
    def __init__(self, vm_url: str | None = None):
        self._counters: dict[str, Counter] = {}
        self._gauges: dict[str, Gauge] = {}
        self._histograms: dict[str, Histogram] = {}
        self._vm_url = vm_url

    def _get_counter(self, name: str, labels: Labels) -> Counter:
        if name not in self._counters:
            self._counters[name] = Counter(name, name, list(labels.keys()), registry=REGISTRY)
        return self._counters[name]

    def _get_gauge(self, name: str, labels: Labels) -> Gauge:
        if name not in self._gauges:
            self._gauges[name] = Gauge(name, name, list(labels.keys()), registry=REGISTRY)
        return self._gauges[name]

    def _get_histogram(self, name: str, labels: Labels) -> Histogram:
        if name not in self._histograms:
            buckets = _HISTOGRAM_BUCKETS.get(name, Histogram.DEFAULT_BUCKETS)
            self._histograms[name] = Histogram(name, name, list(labels.keys()), registry=REGISTRY, buckets=buckets)
        return self._histograms[name]

    def inc(self, name: str, labels: Labels, value: float = 1) -> None:
        self._get_counter(name, labels).labels(**labels).inc(value)

    def set(self, name: str, labels: Labels, value: float) -> None:
        self._get_gauge(name, labels).labels(**labels).set(value)

    def observe(self, name: str, labels: Labels, value: float) -> None:
        self._get_histogram(name, labels).labels(**labels).observe(value)

    def start_server(self, port: int) -> None:
        start_http_server(port, registry=REGISTRY)

    async def metric_names(self) -> list[str]:
        return await self._catalog("label/__name__/values", '{job="bot"}')

    async def metric_labels(self, metric: str) -> list[str]:
        return await self._catalog("labels", '{job="bot",__name__=' + json.dumps(metric) + '}')

    async def _catalog(self, path: str, selector: str) -> list[str]:
        if not self._vm_url:
            raise MetricQueryError("VictoriaMetrics URL is not configured")
        end = int(time())
        params = {"match[]": selector, "start": end - 540 * 86400, "end": end}
        try:
            async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=15)) as session:
                async with session.get(f"{self._vm_url}/api/v1/{path}", params=params) as response:
                    response.raise_for_status()
                    payload = await response.json()
                    if payload.get("status") != "success" or not isinstance(payload.get("data"), list):
                        raise MetricQueryError("Invalid metric catalog")
                    return sorted(payload["data"])
        except (aiohttp.ClientError, TimeoutError, ValueError) as exc:
            raise MetricQueryError("Could not read metric catalog") from exc

    async def query(self, promql: str, *, strict: bool = False) -> list[MetricSample]:
        if not self._vm_url:
            if strict:
                raise MetricQueryError("VictoriaMetrics URL is not configured")
            return []
        try:
            async with aiohttp.ClientSession() as session:
                async with session.get(
                    f"{self._vm_url}/api/v1/query",
                    params={"query": promql},
                ) as resp:
                    data = await resp.json()
                    if data.get("status") != "success":
                        logger.warning("VM query failed: %s", data)
                        if strict:
                            raise MetricQueryError(f"VictoriaMetrics query failed: {data}")
                        return []
                    results = []
                    for item in data.get("data", {}).get("result", []):
                        labels = item.get("metric", {})
                        value = float(item.get("value", [0, "0"])[1])
                        results.append(MetricSample(labels=labels, value=value))
                    return results
        except aiohttp.ClientConnectorError as e:
            logger.warning("VM unreachable: %s", e)
            if strict:
                raise MetricQueryError("VictoriaMetrics is unreachable") from e
            return []
        except MetricQueryError:
            raise
        except Exception as e:
            logger.exception("VM query error: %s", e)
            if strict:
                raise MetricQueryError("VictoriaMetrics query error") from e
            return []

    async def query_range(
        self,
        promql: str,
        start: float,
        end: float,
        step: float,
        *,
        strict: bool = False,
    ) -> list[MetricSeries]:
        if not self._vm_url:
            if strict:
                raise MetricQueryError("VictoriaMetrics URL is not configured")
            return []
        try:
            async with aiohttp.ClientSession() as session:
                async with session.get(
                    f"{self._vm_url}/api/v1/query_range",
                    params={
                        "query": promql,
                        "start": f"{start}",
                        "end": f"{end}",
                        "step": f"{step}",
                    },
                ) as resp:
                    data = await resp.json()
                    if data.get("status") != "success":
                        logger.warning("VM range query failed: %s", data)
                        if strict:
                            raise MetricQueryError(f"VictoriaMetrics range query failed: {data}")
                        return []
                    results: list[MetricSeries] = []
                    for item in data.get("data", {}).get("result", []):
                        labels = item.get("metric", {})
                        points: list[tuple[float, float]] = []
                        for ts, val in item.get("values", []) or []:
                            try:
                                points.append((float(ts), float(val)))
                            except (TypeError, ValueError):
                                continue
                        results.append(MetricSeries(labels=labels, points=points))
                    return results
        except aiohttp.ClientConnectorError as e:
            logger.warning("VM unreachable: %s", e)
            if strict:
                raise MetricQueryError("VictoriaMetrics is unreachable") from e
            return []
        except MetricQueryError:
            raise
        except Exception as e:
            logger.exception("VM range query error: %s", e)
            if strict:
                raise MetricQueryError("VictoriaMetrics range query error") from e
            return []
