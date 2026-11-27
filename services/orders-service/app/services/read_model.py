"""The order view shared by the API, the internal endpoints and the Saga."""
from ..core.database import transaction
from ..exceptions.errors import order_not_found
from ..repositories import orders, promos, sagas
from ..security.dependencies import roles

PUBLIC_SAGA_FIELDS = ['step', 'payment_id', 'attempts', 'failure_code', 'next_attempt_at']


def read_contact(order_id):
    with transaction() as conn:
        contact = orders.contact(conn, order_id)
    if contact is None:
        order_not_found()
    return contact


def read_order(order_id, user=None, internal_view=False):
    with transaction() as conn:
        order = orders.by_id(conn, order_id)
        if order is None:
            order_not_found()
        if user and order['auth_user_id'] != user['user_id'] and not roles(user) & {'admin', 'staff'}:
            order_not_found()
        order['items'] = orders.items(conn, order_id)
        order['promo'] = promos.for_order(conn, order_id)
        saga = sagas.by_order(conn, order_id)
        order['saga'] = saga if internal_view else {k: saga[k] for k in PUBLIC_SAGA_FIELDS} if saga else None
        order['complete'] = saga is None or saga['step'] == 'DONE'
        return order
