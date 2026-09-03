import logging
from typing import Optional

from opentelemetry import trace
from opentelemetry.exporter.otlp.proto.http.trace_exporter import OTLPSpanExporter
from opentelemetry.sdk.resources import Resource
from opentelemetry.sdk.trace import TracerProvider
from opentelemetry.sdk.trace.export import SimpleSpanProcessor, SpanExporter
from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter

from reference_agent.config import agent_config

logger = logging.getLogger("reference_agent.tracer")

_provider: Optional[TracerProvider] = None
_in_memory_exporter: Optional[InMemorySpanExporter] = None


def setup_telemetry(
    endpoint: Optional[str] = None,
    use_in_memory: bool = False,
    custom_exporter: Optional[SpanExporter] = None
) -> TracerProvider:
    """Configures or reconfigures the OpenTelemetry tracer provider."""
    global _provider, _in_memory_exporter

    resource = Resource.create({
        "service.name": agent_config.OTEL_SERVICE_NAME,
        "service.version": agent_config.AGENT_VERSION,
        "traject.project_id": agent_config.PROJECT_ID,
        "traject.agent_version_id": agent_config.AGENT_VERSION_ID,
        "traject.agent_name": agent_config.AGENT_NAME,
    })

    provider = TracerProvider(resource=resource)

    if use_in_memory:
        _in_memory_exporter = InMemorySpanExporter()
        provider.add_span_processor(SimpleSpanProcessor(_in_memory_exporter))
        logger.info("Configured InMemorySpanExporter for testing")
    elif custom_exporter:
        provider.add_span_processor(SimpleSpanProcessor(custom_exporter))
    else:
        target_endpoint = endpoint or agent_config.OTEL_EXPORTER_OTLP_ENDPOINT
        if not target_endpoint.endswith("/v1/traces"):
            target_endpoint = f"{target_endpoint.rstrip('/')}/v1/traces"

        otlp_exporter = OTLPSpanExporter(endpoint=target_endpoint)
        provider.add_span_processor(SimpleSpanProcessor(otlp_exporter))
        logger.info(f"Configured OTLPSpanExporter pointing to {target_endpoint}")

    try:
        trace.set_tracer_provider(provider)
    except Exception:
        # Provider already set globally in this runtime
        pass

    _provider = provider
    return provider


def get_tracer(name: str = "reference_agent") -> trace.Tracer:
    """Returns a tracer instance from the current provider."""
    global _provider
    if _provider is not None:
        return _provider.get_tracer(name, agent_config.AGENT_VERSION)
    return trace.get_tracer(name, agent_config.AGENT_VERSION)


def get_in_memory_exporter() -> Optional[InMemorySpanExporter]:
    return _in_memory_exporter


def flush_telemetry():
    """Flushes active span processors."""
    if _provider:
        _provider.force_flush()
