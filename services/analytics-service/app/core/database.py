"""Connections to the separate market_analytics database with the read-only market_analytics_api role."""
from market_analytics.config import connect


def serving():
    return connect('api')
