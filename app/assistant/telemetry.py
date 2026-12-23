"""Traces da aplicação, exportados por OTLP/HTTP para o Collector."""

import json
from contextlib import contextmanager

from opentelemetry import trace
from opentelemetry.exporter.otlp.proto.http.trace_exporter import OTLPSpanExporter
from opentelemetry.sdk.resources import Resource
from opentelemetry.sdk.trace import TracerProvider
from opentelemetry.sdk.trace.export import BatchSpanProcessor
from opentelemetry.trace import SpanKind, Status, StatusCode

from . import config


def setup() -> None:
    resource = Resource.create({"service.name": config.OTEL_SERVICE_NAME,
                                "deployment.environment.name": config.APP_ENV})
    provider = TracerProvider(resource=resource)
    exporter = OTLPSpanExporter(endpoint=f"{config.OTEL_EXPORTER_OTLP_ENDPOINT}/v1/traces")
    provider.add_span_processor(BatchSpanProcessor(exporter, schedule_delay_millis=1000))
    trace.set_tracer_provider(provider)


tracer = trace.get_tracer("assistant")


@contextmanager
def span(name: str, kind: SpanKind = SpanKind.INTERNAL):
    """Span de uma etapa. A mensagem e o stacktrace de uma exceção são conteúdo: sem captura, vai só o tipo."""
    with tracer.start_as_current_span(name, kind=kind, record_exception=False,
                                      set_status_on_exception=False) as current:
        try:
            yield current
        except Exception as error:
            current.set_attribute("error.type", type(error).__qualname__)
            current.set_status(Status(StatusCode.ERROR, type(error).__name__))
            if config.CAPTURE_CONTENT:
                current.record_exception(error)
            raise


def set_content(current: trace.Span, key: str, value: str | list) -> None:
    """Grava um atributo de conteúdo, se o ambiente permitir. Listas vão como JSON, com os acentos."""
    if config.CAPTURE_CONTENT:
        current.set_attribute(key, value if isinstance(value, str) else json.dumps(value, ensure_ascii=False))
