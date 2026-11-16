"""Order status driven by logistics (step 5): PAID -> SHIPPED -> DELIVERED.

The Stock service owns parcels and reports their progress here; Orders alone writes its schema.
Idempotent: a repeated or late notification never moves an order backwards. A DELIVERED notice for a
PAID order (SHIPPED notice not yet acknowledged) passes through SHIPPED, the only legal path.
"""
from ..core.database import transaction
from ..exceptions.errors import fail, order_not_found
from ..repositories import orders

PROGRESS = ['PAID', 'SHIPPED', 'DELIVERED']


def record(order_id, status):
    with transaction(f'order:{order_id}:fulfilment:{status}') as conn:
        row = orders.lock_status(conn, order_id)
        if row is None:
            order_not_found()
        current = row['status']
        if current not in PROGRESS:
            fail(409, 'ORDER_NOT_FULFILLABLE', f'Order in status {current} does not follow logistics')
        for step in PROGRESS[PROGRESS.index(current) + 1:PROGRESS.index(status) + 1]:
            orders.set_status(conn, order_id, step)
            current = step
    return {'order_id': order_id, 'status': current}
