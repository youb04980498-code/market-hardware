"""Fixed monitoring queries and safe trace summaries (no headers, span attributes, logs or customer data)."""
from datetime import UTC, datetime

import httpx

from ..clients import monitoring

CURRENT = {
    'availability': 'up',
    'request_rate': 'sum by(service)(rate(market_http_requests_total[5m]))',
    'error_rate': 'sum by(service)(rate(market_http_requests_total{status=~"5.."}[5m]))',
    'p95_seconds': 'histogram_quantile(0.95,sum by(le,service)(rate(market_http_duration_seconds_bucket[5m])))',
    'p50_seconds': 'histogram_quantile(0.50,sum by(le,service)(rate(market_http_duration_seconds_bucket[5m])))',
    'p99_seconds': 'histogram_quantile(0.99,sum by(le,service)(rate(market_http_duration_seconds_bucket[5m])))',
    'process_cpu': 'rate(process_cpu_seconds_total{job="commerce"}[5m])',
    'process_memory_bytes': 'process_resident_memory_bytes{job="commerce"}',
    'kafka_lag': 'market_kafka_lag', 'freshness_seconds': 'market_analytics_freshness_seconds',
    'spark_input_rate': 'market_spark_input_rows_per_second',
}
HISTORY = {
    'p50': 'histogram_quantile(0.5,sum by(le,service)(rate(market_http_duration_seconds_bucket[5m])))',
    'p95': 'histogram_quantile(0.95,sum by(le,service)(rate(market_http_duration_seconds_bucket[5m])))',
    'p99': 'histogram_quantile(0.99,sum by(le,service)(rate(market_http_duration_seconds_bucket[5m])))',
    'traffic': 'sum by(service)(rate(market_http_requests_total[5m]))',
    'errors': 'sum by(service)(rate(market_http_requests_total{status=~"5.."}[5m]))',
}
LINKS = {'grafana': 'http://localhost:3000', 'tracing': 'http://localhost:16686', 'prometheus': 'http://localhost:9090'}
HISTORY_SECONDS = 1800
HISTORY_STEP = 60


def current():
    result, errors = monitoring.instant(CURRENT)
    return {'observed_at': datetime.now(UTC).isoformat(), 'infrastructure_alerts': result.pop('infrastructure_alerts', None),
        'metrics': result, 'unavailable': errors, 'links': LINKS}


def history():
    # Bounded fixed queries: the browser cannot submit PromQL, URLs or arbitrary time spans.
    end = int(datetime.now(UTC).timestamp())
    result, unavailable = monitoring.ranges(HISTORY, end - HISTORY_SECONDS, end, HISTORY_STEP)
    return {'observed_at': datetime.now(UTC).isoformat(), 'window_seconds': HISTORY_SECONDS,
        'step_seconds': HISTORY_STEP, 'series': result, 'unavailable': unavailable}


def recent_traces(service):
    try:
        return {'items': [trace_summary(t, service) for t in monitoring.traces(service)], 'unavailable': False}
    except (httpx.HTTPError, ValueError, KeyError, TypeError):
        return {'items': [], 'unavailable': True}


def trace_summary(trace, service):
    spans = trace.get('spans', [])
    processes = trace.get('processes', {})
    own = [s for s in spans if processes.get(s.get('processID'), {}).get('serviceName') == service]
    root = min(own or spans, key=lambda s: s.get('startTime', 0), default={})
    return {'trace_id': trace['traceID'], 'service': service, 'operation': root.get('operationName', 'Unknown'),
        'duration_ms': root.get('duration', 0) / 1000, 'started_at_us': root.get('startTime'),
        'error': any(t.get('key') == 'error' and t.get('value') is True for s in spans for t in s.get('tags', []))}
