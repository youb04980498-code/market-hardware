"""Checkout waiting room (step 6b): bounded concurrent checkouts, 429 CHECKOUT_QUEUE with Retry-After."""
import threading

import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient

from market_common.common import create_app
from orders_service.services import admission


@pytest.fixture
def one_slot(monkeypatch):
    monkeypatch.setenv('ORDERS_CHECKOUT_CONCURRENCY', '1')
    monkeypatch.setenv('ORDERS_CHECKOUT_WAIT_SECONDS', '0.05')
    monkeypatch.setattr(admission, '_slots', {'size': None, 'semaphore': None})


def test_a_checkout_beyond_the_slots_is_queued_with_a_retry_delay(one_slot):
    entered, leave = threading.Event(), threading.Event()

    def holder():
        with admission.admitted():
            entered.set()
            leave.wait(5)
    thread = threading.Thread(target=holder)
    thread.start()
    entered.wait(5)
    with pytest.raises(HTTPException) as queued, admission.admitted():
        pass
    leave.set()
    thread.join()
    assert (queued.value.status_code, queued.value.detail['code']) == (429, 'CHECKOUT_QUEUE')
    assert 2 <= int(queued.value.headers['Retry-After']) <= 5
    with admission.admitted():  # the slot is free again once the first checkout ended
        pass


def test_a_failed_checkout_gives_its_slot_back(one_slot):
    for _ in range(3):
        with pytest.raises(ValueError), admission.admitted():
            raise ValueError('checkout failed')
    with admission.admitted():
        pass


def test_the_retry_delay_reaches_the_client():
    app = create_app('orders-test')

    @app.get('/busy')
    def busy():
        raise HTTPException(status_code=429, headers={'Retry-After': '3'},
                            detail={'code': 'CHECKOUT_QUEUE', 'message': 'High demand'})
    response = TestClient(app).get('/busy')
    assert response.status_code == 429 and response.headers['Retry-After'] == '3'
    assert response.json()['error']['code'] == 'CHECKOUT_QUEUE'
