"""Analytics service identity and settings, read from the environment (the local .env is a fallback)."""
from market_analytics.config import env

SERVICE = 'analytics'


def low_stock_threshold():
    return int(env().get('ANALYTICS_LOW_STOCK_THRESHOLD', '5'))


def auth_url():
    return env().get('AUTH_URL', 'http://127.0.0.1:8080')


def prometheus_url():
    return env().get('PROMETHEUS_URL', 'http://prometheus:9090')


def alertmanager_url():
    return env().get('ALERTMANAGER_URL', 'http://alertmanager:9093')


def jaeger_url():
    return env().get('JAEGER_QUERY_URL', 'http://jaeger:16686')
