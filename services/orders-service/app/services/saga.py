"""Persisted checkout orchestrator. No SQL transaction spans an HTTP call.

Steps: RESERVE -> PAY -> FINALIZE -> DONE, with compensations RELEASE, REFUND and REFUND_RELEASE.
The API drives a new Saga inline; the checkout-saga worker resumes due or crashed ones.
"""
import logging
import os
from datetime import timedelta
from uuid import uuid4

from market_common.common import CORRELATION, RemoteError, env, now

from ..clients import inventory, payments
from ..core.database import transaction
from ..repositories import orders, sagas
from .pricing import stock_lines
from .read_model import read_order

LOG = logging.getLogger('checkout-saga')


def claim(order_id=None):
    owner = uuid4()
    with transaction() as conn:
        row = sagas.next_due(conn, order_id)
        if row is None:
            return None
        claimed = sagas.lease(conn, owner, row['order_id'])
        sagas.start_attempt(conn, owner, row['order_id'], row['step'])
        return claimed


def advance(job, step, status=None, payment_id=None, failure=None):
    with transaction(f"saga:{job['order_id']}:{job['step']}") as conn:
        current = sagas.lock_leased(conn, job['order_id'], job['lease_owner'], job['step'])
        if current is None:
            return
        if step == 'PAY' and current['cancel_requested']:
            step = 'RELEASE'
        if step == 'FINALIZE' and current['cancel_requested']:
            step = 'REFUND'
        if status:
            if step == 'DONE' and job['step'] == 'RELEASE' and current['cancel_requested']:
                status = 'CANCELLED'
            orders.set_status(conn, job['order_id'], status)
        sagas.move(conn, job['order_id'], step, payment_id, failure)
        sagas.finish_attempt(conn, job['lease_owner'], 'ADVANCED:' + step)


def retry(job, code):
    delay = min(60, 2 ** min(job['attempts'] + 1, 6))
    with transaction() as conn:
        sagas.finish_attempt(conn, job['lease_owner'], 'RETRY:' + code)
        sagas.schedule_retry(conn, job['order_id'], job['lease_owner'], job['step'], code, now() + timedelta(seconds=delay))
    LOG.warning('Saga retry order_id=%s step=%s code=%s', job['order_id'], job['step'], code)


def fault(job, name):
    if job['fault'] != name or job['fault_consumed'] or env().get('COMMERCE_TESTING') != '1':
        return False
    with transaction() as conn:
        row = sagas.consume_fault(conn, job['order_id'], job['lease_owner'], job['step'])
    if row and name.startswith('crash_'):
        if os.environ.get('COMMERCE_PROCESS') != 'worker':
            raise RuntimeError('Crash injection is worker-only')
        os._exit(73)
    return row is not None


def pause(job):
    if job['fault'] != 'pause_after_reserve' or job['fault_consumed']:
        return False
    with transaction() as conn:
        row = sagas.postpone_one_hour(conn, job['order_id'], job['step'], job['lease_owner'])
    return row is not None


def step(job):
    order = read_order(job['order_id'], internal_view=True)
    oid = job['order_id']
    stage = job['step']
    if stage == 'RESERVE':
        if order['saga']['cancel_requested']:
            advance(job, 'RELEASE')
            return
        inventory.reserve(oid, job['reservation_ttl'], stock_lines(order['items']))
        if pause(job):
            return
        fault(job, 'crash_after_reserve')
        advance(job, 'PAY', 'STOCK_RESERVED')
    elif stage == 'PAY':
        payment = payments.for_order(oid)
        if payment is None and order['saga']['cancel_requested']:
            advance(job, 'RELEASE')
            return
        if payment is None or payment['status'] == 'PENDING':
            payment = payments.charge(oid, order['total_cents'], job['simulation'])
        fault(job, 'crash_after_payment')
        if payment['status'] == 'SUCCEEDED':
            advance(job, 'FINALIZE', payment_id=payment['payment_id'])
        elif payment['status'] == 'REFUNDED':
            advance(job, 'REFUND_RELEASE', payment_id=payment['payment_id'])
        elif payment['status'] == 'FAILED':
            advance(job, 'RELEASE', payment_id=payment['payment_id'], failure='PAYMENT_DECLINED')
        else:
            retry(job, 'PAYMENT_PENDING')
    elif stage == 'FINALIZE':
        if fault(job, 'finalize_fail_once'):
            raise RemoteError(503, 'INJECTED_FINALIZATION_OUTAGE')
        if fault(job, 'finalize_permanent'):
            raise RemoteError(409, 'INJECTED_FINALIZATION_REJECTION')
        inventory.confirm(oid)
        fault(job, 'crash_after_finalize')
        advance(job, 'DONE', 'PAID')
    elif stage == 'RELEASE':
        if fault(job, 'compensation_fail_once'):
            raise RemoteError(503, 'INJECTED_COMPENSATION_OUTAGE')
        inventory.release(oid)
        advance(job, 'DONE', 'PAYMENT_FAILED')
    elif stage == 'REFUND':
        payment = payments.for_order(oid)
        if not payment or payment['status'] not in ('SUCCEEDED', 'REFUNDED'):
            retry(job, 'REFUND_RECONCILIATION_PENDING')
            return
        if payment['status'] != 'REFUNDED':
            payments.refund(payment['payment_id'], order['total_cents'], f'saga-refund:{oid}')
        advance(job, 'REFUND_RELEASE')
    elif stage == 'REFUND_RELEASE':
        inventory.release(oid)
        advance(job, 'DONE', 'REFUNDED')


def drive(order_id=None, limit=8):
    for _ in range(limit):
        job = claim(order_id)
        if job is None:
            return
        token = CORRELATION.set(str(job['correlation_id']))
        try:
            from opentelemetry import trace
            from opentelemetry.propagate import extract

            from market_common.telemetry import PROVIDERS
            provider = PROVIDERS.get('orders')
            tracer = provider.get_tracer('checkout-saga') if provider else trace.get_tracer('checkout-saga')
            with tracer.start_as_current_span('checkout.' + job['step'].lower(),
                    context=extract({'traceparent': job.get('traceparent') or ''})):
                step(job)
        except RemoteError as exc:
            if job['step'] == 'RESERVE' and exc.status in (400, 404, 409, 422):
                advance(job, 'RELEASE', failure='INVENTORY_REJECTED')
            elif job['step'] == 'FINALIZE' and exc.status in (400, 404, 409, 422):
                advance(job, 'REFUND', failure='FINALIZATION_REJECTED')
            else:
                retry(job, exc.code)
        except Exception as exc:  # noqa: BLE001 -- persisted orchestration boundary
            retry(job, type(exc).__name__)
        finally:
            with transaction() as conn:
                sagas.release_lease(conn, job['order_id'], job['lease_owner'])
            CORRELATION.reset(token)
