"""Auth service identity and settings, read from the environment (the local .env is a fallback)."""
from market_common.common import env

SERVICE = 'auth'
REFRESH_COOKIE = 'market_refresh'
SESSION_COOKIE = 'market_session'
REFRESH_SECONDS = 7 * 24 * 60 * 60


def access_token_seconds():
    return int(env().get('ACCESS_TOKEN_SECONDS', '900'))


def rate_limit_per_minute():
    return int(env().get('AUTH_RATE_LIMIT', '60'))


def cookie_secure():
    return env().get('AUTH_COOKIE_SECURE', '0').lower() in {'1', 'true', 'yes'}
