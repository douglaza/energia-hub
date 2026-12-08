from contextlib import contextmanager
from functools import wraps
from time import perf_counter
from typing import ParamSpec, TypeVar

from opentelemetry import trace
from opentelemetry.exporter.otlp.proto.grpc.trace_exporter import OTLPSpanExporter
from opentelemetry.sdk.resources import Resource
from opentelemetry.sdk.trace import TracerProvider
from opentelemetry.sdk.trace.export import BatchSpanProcessor
from opentelemetry.trace import Status, StatusCode
from prometheus_client import CollectorRegistry, Counter, Histogram, make_asgi_app

P = ParamSpec("P")
R = TypeVar("R")

PROMETHEUS_REGISTRY = CollectorRegistry()

DOCUMENTS_PROCESSED = Counter(
    "documents_processed_total",
    "Document processing runs completed or failed.",
    ("workflow", "outcome"),
    registry=PROMETHEUS_REGISTRY,
)
ANALYSIS_DURATION = Histogram(
    "analysis_duration_seconds",
    "Duration of the single-agent document analysis endpoint.",
    registry=PROMETHEUS_REGISTRY,
)
LLM_REQUESTS = Counter(
    "llm_requests_total",
    "Requests sent to the configured LLM provider.",
    ("provider", "operation", "outcome"),
    registry=PROMETHEUS_REGISTRY,
)
MULTI_AGENT_RUNS = Counter(
    "multi_agent_runs_total",
    "Multi-agent workflow runs completed or failed.",
    ("outcome",),
    registry=PROMETHEUS_REGISTRY,
)


def metrics_asgi_app():
    return make_asgi_app(registry=PROMETHEUS_REGISTRY)


def configure_tracing(endpoint: str, service_name: str) -> TracerProvider:
    provider = TracerProvider(
        resource=Resource.create({"service.name": service_name})
    )
    provider.add_span_processor(
        BatchSpanProcessor(
            OTLPSpanExporter(endpoint=endpoint, insecure=endpoint.startswith("http://"))
        )
    )
    trace.set_tracer_provider(provider)
    return provider


def traced(name: str):
    def decorate(function):
        @wraps(function)
        def wrapped(*args: P.args, **kwargs: P.kwargs) -> R:
            with trace.get_tracer("energia_hub").start_as_current_span(
                name,
                record_exception=False,
                set_status_on_exception=False,
            ) as span:
                try:
                    return function(*args, **kwargs)
                except Exception as exc:
                    span.set_status(Status(StatusCode.ERROR, type(exc).__name__))
                    raise

        return wrapped

    return decorate


@contextmanager
def trace_span(name: str):
    with trace.get_tracer("energia_hub").start_as_current_span(
        name,
        record_exception=False,
        set_status_on_exception=False,
    ) as span:
        try:
            yield span
        except Exception as exc:
            span.set_status(Status(StatusCode.ERROR, type(exc).__name__))
            raise


@contextmanager
def observe_llm_request(provider: str, operation: str):
    try:
        with trace_span("llm.request") as span:
            span.set_attribute("llm.provider", provider)
            span.set_attribute("llm.operation", operation)
            yield span
    except Exception:
        LLM_REQUESTS.labels(
            provider=provider,
            operation=operation,
            outcome="error",
        ).inc()
        raise
    else:
        LLM_REQUESTS.labels(
            provider=provider,
            operation=operation,
            outcome="success",
        ).inc()


def observe_analysis_duration(function):
    @wraps(function)
    def wrapped(*args: P.args, **kwargs: P.kwargs) -> R:
        started_at = perf_counter()
        try:
            return function(*args, **kwargs)
        finally:
            ANALYSIS_DURATION.observe(perf_counter() - started_at)

    return wrapped
