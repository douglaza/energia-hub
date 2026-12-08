import pytest
from opentelemetry.sdk.trace import TracerProvider
from opentelemetry.sdk.trace.export import SimpleSpanProcessor
from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter

from app.services.observability import trace_span


def test_metrics_endpoint_is_public_for_prometheus_scraping(client):
    response = client.get("/metrics", headers={"Authorization": ""})

    assert response.status_code == 200
    assert "documents_processed_total" in response.text


def test_trace_spans_do_not_export_exception_messages(monkeypatch):
    exporter = InMemorySpanExporter()
    provider = TracerProvider()
    provider.add_span_processor(SimpleSpanProcessor(exporter))
    monkeypatch.setattr(
        "app.services.observability.trace.get_tracer",
        provider.get_tracer,
    )

    with pytest.raises(ValueError, match="sensitive document text"):
        with trace_span("document.test"):
            raise ValueError("sensitive document text")

    span = exporter.get_finished_spans()[0]
    assert span.status.description == "ValueError"
    assert span.events == ()
    assert "sensitive document text" not in repr(span)
    provider.shutdown()
