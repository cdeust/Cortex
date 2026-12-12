"""OTLP telemetry exporter (infrastructure) -- optional, OFF by default.

Activation:
  Set ``OTEL_EXPORTER_OTLP_ENDPOINT`` (the standard OTel SDK env var) to
  opt in. Absent that var, ``build_otel_exporter()`` returns ``None`` and
  nothing is wired -- the local, no-egress
  ``~/.claude/methodology/telemetry.jsonl`` sink (core/telemetry.py)
  remains the sole sink, preserving the default compliance posture: zero
  network egress unless the operator explicitly configures an endpoint.
  ``OTEL_SERVICE_NAME`` optionally overrides the reported service name
  (default ``cortex-mcp``).

source: ADR-0536"""

from __future__ import annotations

import logging
import math
import os
import threading
from typing import Any

logger = logging.getLogger(__name__)

_warned: set[str] = set()
_warn_lock = threading.Lock()
_MISSING_SDK = (
    "OTEL_EXPORTER_OTLP_ENDPOINT is set but opentelemetry-sdk is not "
    "installed. Install the optional extra to enable OTLP export: "
    "pip install 'hypermnesia-mcp[otel]'. Local telemetry.jsonl "
    "logging is unaffected."
)
_INVALID_TIMEOUT = "Negative OTEL_METRIC_EXPORT_TIMEOUT ignored; using 30000 ms."


def _warn_once(message: str) -> None:
    with _warn_lock:
        if message in _warned:
            return
        _warned.add(message)
    logger.warning(message)


def _reader_timeout_override() -> float | None:
    """Adapt only the SDK-rejected numeric timeouts. None delegates parsing to it."""
    raw = os.environ.get("OTEL_METRIC_EXPORT_TIMEOUT")
    if raw is None:
        return None
    try:
        timeout = float(raw)
    except ValueError:
        return None
    # source: https://opentelemetry.io/docs/specs/otel/configuration/common/#timeout
    # Zero means no reader deadline. The OTLP transport keeps its separate timeout.
    if timeout == 0:
        return math.inf
    if timeout < 0:
        _warn_once(_INVALID_TIMEOUT)
        # Passing None here would make the SDK read the negative environment again.
        return 30_000
    return None


class OtelTelemetryExporter:
    """Adapts ``telemetry.record()`` samples to OTel metric instruments.

    precondition: ``meter`` is a live ``opentelemetry.metrics.Meter``.
        postcondition: each ``export()`` call records exactly one point on
                       each of the three cortex.* instruments below, tagged
                       with {tool: op, status: ok|fail}; an instrument error
                       is caught and logged at debug level, never raised.

    source: ADR-0536"""

    def __init__(self, meter: Any) -> None:
        self._duration = meter.create_histogram(
            "cortex.tool.duration",
            unit="ms",
            description="Per-call latency of a Cortex MCP tool handler.",
        )
        self._calls = meter.create_counter(
            "cortex.tool.calls",
            description="Number of Cortex MCP tool handler invocations.",
        )
        self._results = meter.create_histogram(
            "cortex.recall.results",
            description="result_count reported by a Cortex MCP tool call.",
        )

    def export(self, sample: dict[str, Any]) -> None:
        op = str(sample.get("op", "unknown"))
        ok = bool(sample.get("ok", True))
        # source: issue #660 (a skipped operation is its own status, not "fail")
        status = "ok" if ok else "skipped" if sample.get("skipped") else "fail"
        attributes = {"tool": op, "status": status}
        try:
            self._duration.record(float(sample.get("latency_ms", 0.0)), attributes)
            self._calls.add(1, attributes)
            result_count = sample.get("result_count", 0)
            if result_count:
                self._results.record(float(result_count), attributes)
        except Exception:  # noqa: BLE001 — last-resort boundary — failure is logged; degraded mode continues
            # source: ADR-0536
            logger.debug("OTLP metric export failed", exc_info=True)


def build_otel_exporter() -> OtelTelemetryExporter | None:
    """Build the OTLP exporter iff ``OTEL_EXPORTER_OTLP_ENDPOINT`` is set.

    precondition: none.
        postcondition: returns ``None`` when the env var is absent (default
                       OFF, zero behavior change from pre-#122 Cortex) or
                       when ``opentelemetry-sdk`` is not importable (logs one
                       warning). Otherwise
                       returns a live ``OtelTelemetryExporter`` backed by a
                       periodic-exporting OTLP metric pipeline; the SDK
                       resolves endpoint/headers/protocol from the standard
                       ``OTEL_EXPORTER_OTLP_*`` env vars itself.

    source: ADR-0536"""
    endpoint = os.environ.get("OTEL_EXPORTER_OTLP_ENDPOINT")
    if not endpoint:
        return None
    try:
        from opentelemetry.exporter.otlp.proto.http.metric_exporter import (  # noqa: PLC0415 — optional-feature probe: ImportError here is a handled degraded mode
            OTLPMetricExporter,
        )
        from opentelemetry.sdk.metrics import MeterProvider  # noqa: PLC0415 — optional-feature probe: ImportError here is a handled degraded mode
        from opentelemetry.sdk.metrics.export import PeriodicExportingMetricReader  # noqa: PLC0415 — optional-feature probe: ImportError here is a handled degraded mode
        from opentelemetry.sdk.resources import Resource  # noqa: PLC0415 — optional-feature probe: ImportError here is a handled degraded mode
    except ImportError:
        _warn_once(_MISSING_SDK)
        return None

    service_name = os.environ.get("OTEL_SERVICE_NAME", "cortex-mcp")
    resource = Resource.create({"service.name": service_name})
    reader = PeriodicExportingMetricReader(
        OTLPMetricExporter(), export_timeout_millis=_reader_timeout_override()
    )
    provider = MeterProvider(resource=resource, metric_readers=[reader])
    meter = provider.get_meter("cortex.telemetry")
    return OtelTelemetryExporter(meter)
