"""Platform metrics, exposed at /metrics in Prometheus text format.

SYSTEM_DESIGN.md §16 names the metrics the platform must publish:
traces_ingested, ingestion_errors, queue_lag, evaluation_duration,
evaluator_error_rate, judge_latency and regression_count. Each one below maps to
a named item on that list.

These describe *pipeline health*, which §16 requires be visible independently of
agent quality — agent quality is what the evaluation results themselves report.
"""
import logging

from prometheus_client import CollectorRegistry, Counter, Gauge, Histogram

logger = logging.getLogger("traject.metrics")

# A dedicated registry keeps Traject's series separate from any default
# collectors, and makes the metrics resettable in tests.
REGISTRY = CollectorRegistry()

traces_ingested = Counter(
    "traject_traces_ingested_total",
    "OTLP traces accepted by the ingestion route.",
    ["project_id"],
    registry=REGISTRY,
)

spans_ingested = Counter(
    "traject_spans_ingested_total",
    "Individual spans accepted by the ingestion route.",
    ["project_id"],
    registry=REGISTRY,
)

ingestion_errors = Counter(
    "traject_ingestion_errors_total",
    "Ingestion failures, labelled by the stage that failed.",
    ["stage"],
    registry=REGISTRY,
)

queue_lag = Gauge(
    "traject_queue_lag",
    "Entries in the Redis trace stream not yet acknowledged by the worker group.",
    registry=REGISTRY,
)

evaluation_duration = Histogram(
    "traject_evaluation_duration_seconds",
    "Wall-clock duration of an evaluation run.",
    buckets=(0.05, 0.1, 0.25, 0.5, 1, 2.5, 5, 10, 30, 60, 300),
    registry=REGISTRY,
)

evaluator_runs = Counter(
    "traject_evaluator_runs_total",
    "Evaluator invocations, labelled by evaluator and outcome. "
    "evaluator_error_rate = errors / total over this counter.",
    ["evaluator", "outcome"],
    registry=REGISTRY,
)

judge_latency = Histogram(
    "traject_judge_latency_seconds",
    "LLM-judge grading latency, labelled by the backend that graded.",
    ["grader"],
    buckets=(0.01, 0.05, 0.1, 0.25, 0.5, 1, 2.5, 5, 10, 30),
    registry=REGISTRY,
)

regression_count = Counter(
    "traject_regressions_detected_total",
    "Regression events written, labelled by severity.",
    ["severity"],
    registry=REGISTRY,
)

alerts_dispatched = Counter(
    "traject_alerts_dispatched_total",
    "Outbound regression alerts, labelled by webhook kind and delivery status.",
    ["kind", "status"],
    registry=REGISTRY,
)


async def refresh_queue_lag(redis_client, stream_key: str, group: str) -> None:
    """Samples Redis stream lag into the gauge. Never raises."""
    if redis_client is None:
        return
    try:
        groups = await redis_client.xinfo_groups(stream_key)
        for info in groups:
            name = info.get("name") or info.get(b"name")
            if isinstance(name, bytes):
                name = name.decode()
            if name == group:
                pending = info.get("lag")
                if pending is None:
                    pending = info.get("pending", 0)
                queue_lag.set(float(pending or 0))
                return
    except Exception as e:
        # A missing stream or consumer group is normal before the first trace.
        logger.debug(f"Could not sample queue lag: {e}")
