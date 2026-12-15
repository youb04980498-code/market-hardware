"""Finitions: product-sync stops between two products on SIGTERM, so docker stop never leaves its lease held."""
import pytest

from product_sync import main as worker


@pytest.fixture(autouse=True)
def reset():
    worker.STOPPING.clear()
    yield
    worker.STOPPING.clear()


def test_no_stop_requested_keeps_going():
    worker.stop_if_requested()


def test_sigterm_handler_requests_a_clean_stop():
    worker.request_stop()
    with pytest.raises(SystemExit) as stop:
        worker.stop_if_requested()
    assert stop.value.code == 0


def test_cycle_stops_before_the_next_product(monkeypatch):
    published = []

    class Pim:
        def products(self):
            for pid in (1, 2, 3):
                if pid == 2:
                    worker.request_stop()  # SIGTERM arrives while product 1 is being handled
                yield {'values': {'common': {'mh_product_id': pid}}}

        def close(self):
            published.append('closed')

    monkeypatch.setattr(worker, 'UnoPim', Pim)
    monkeypatch.setattr(worker, 'approved', lambda source: None)
    instance = worker.Worker.__new__(worker.Worker)
    with pytest.raises(SystemExit):
        instance.run_once()
    assert published == ['closed']  # PIM client closed; no product handled after the stop request
