"""Server-side proxies to Prometheus, Alertmanager and Jaeger. The browser never sends PromQL or URLs."""
import httpx

from ..core.config import alertmanager_url, jaeger_url, prometheus_url


def instant(queries):
    result, errors = {}, []
    with httpx.Client(timeout=3, trust_env=False) as client:
        for key, query in queries.items():
            try:
                response = client.get(prometheus_url() + '/api/v1/query', params={'query': query})
                response.raise_for_status()
                result[key] = response.json()['data']['result']
            except (httpx.HTTPError, ValueError, KeyError):
                result[key] = None
                errors.append(key)
        try:
            response = client.get(alertmanager_url() + '/api/v2/alerts')
            response.raise_for_status()
            result['infrastructure_alerts'] = response.json()
        except (httpx.HTTPError, ValueError):
            result['infrastructure_alerts'] = None
            errors.append('infrastructure_alerts')
    return result, errors


def ranges(queries, start, end, step):
    result, unavailable = {}, []
    with httpx.Client(timeout=3, trust_env=False) as client:
        for key, query in queries.items():
            try:
                response = client.get(prometheus_url() + '/api/v1/query_range',
                    params={'query': query, 'start': start, 'end': end, 'step': step})
                response.raise_for_status()
                result[key] = response.json()['data']['result']
            except (httpx.HTTPError, ValueError, KeyError):
                result[key] = None
                unavailable.append(key)
    return result, unavailable


def traces(service, limit=10):
    """Raw Jaeger traces; raises httpx.HTTPError or KeyError/ValueError when unavailable."""
    with httpx.Client(timeout=3, trust_env=False) as client:
        response = client.get(jaeger_url() + '/api/traces',
            params={'service': service, 'limit': limit, 'lookback': '1h'})
        response.raise_for_status()
        return response.json()['data'][:limit]
