"""The jury demonstration script runs end to end (step 10), so it cannot break silently before the defence.

Runs scripts/demo_jury.py without pauses against the running platform: isolated TEST warehouse, fresh promo code.
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / 'scripts'))
import demo_jury


def test_demo_script_runs_order_delivery_alert_and_return():
    result = demo_jury.Demo(auto=True, step_seconds=0).run()
    order = result['order']
    assert order['status'] == 'PAID' and order['discount_cents'] > 0
    assert result['delivered']['status'] == 'DELIVERED'
    assert result['late_shipment_id']
    assert result['stock_after'] == result['stock_before'] + 1
    refund = result['refund']
    assert refund['status'] == 'REFUNDED'
    # 1 of 2 units, net of the order discount in proportion
    assert refund['refund_cents'] == round((order['total_cents']) / 2)
