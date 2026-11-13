"""Focused coverage for the read-only monitoring UI additions."""
import json
from pathlib import Path

from fastapi import FastAPI, Header, HTTPException
from fastapi.testclient import TestClient

from analytics_service.main import app as service_app
from analytics_service.routers import operations
from analytics_service.security.staff import staff
from analytics_service.services.observability import trace_summary

CONTRACT = Path(__file__).resolve().parents[3] / 'contracts/openapi/analytics.v1.json'


def test_trace_summary_excludes_sensitive_attributes():
    trace = {'traceID': 'a' * 32, 'processes': {'p': {'serviceName': 'orders'}}, 'spans': [
        {'processID': 'p', 'operationName': 'POST /api/orders', 'duration': 1500, 'startTime': 123,
         'tags': [{'key': 'authorization', 'value': 'private'}, {'key': 'error', 'value': True}],
         'logs': [{'token': 'private'}]}]}
    result = trace_summary(trace, 'orders')
    assert result == {'trace_id': 'a' * 32, 'service': 'orders', 'operation': 'POST /api/orders',
        'duration_ms': 1.5, 'started_at_us': 123, 'error': True}
    assert 'private' not in str(result)


def test_new_monitoring_routes_retain_staff_dependency_and_validate_service():
    def fake_staff(authorization: str | None = Header(None)):
        raise HTTPException(status_code=401 if authorization is None else 403)
    app = FastAPI()
    app.include_router(operations.router)
    app.dependency_overrides[staff] = fake_staff
    with TestClient(app) as client:
        for path in ('/api/analytics/observability/history', '/api/analytics/observability/traces'):
            assert client.get(path).status_code == 401
            assert client.get(path, headers={'Authorization': 'Bearer customer'}).status_code == 403
    paths = app.openapi()['paths']
    assert not [p for p in paths['/api/analytics/observability/history']['get'].get('parameters', []) if p['in'] == 'query']
    param = next(p for p in paths['/api/analytics/observability/traces']['get']['parameters'] if p['name'] == 'service')
    assert 'orders' in param['schema']['pattern'] and 'http' not in param['schema']['pattern']


def test_public_openapi_matches_versioned_contract():
    assert service_app.openapi() == json.loads(CONTRACT.read_text(encoding='utf-8'))
