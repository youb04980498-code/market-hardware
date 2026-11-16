"""Stock service identity. The service name selects the inventory schema and the market_inventory_api role."""
from market_common.common import env

SERVICE = 'inventory'


def logistics_simulation_enabled() -> bool:
    """1 (default): the simulated warehouse and carrier move shipments on their own. 0: staff only."""
    return env().get('LOGISTICS_SIMULATION', '1') != '0'


def logistics_step_seconds() -> float:
    """Mean delay between two simulated steps (a demo runs a whole delivery in a few minutes)."""
    return max(0.0, float(env().get('LOGISTICS_STEP_SECONDS', '30')))


def default_carrier() -> str:
    return env().get('LOGISTICS_CARRIER', 'SIM_STANDARD')
