"""Transactions on the auth schema with the restricted market_auth_api role."""
from market_common.common import transaction as service_transaction

from .config import SERVICE


def transaction(key=None):
    return service_transaction(SERVICE, key)
