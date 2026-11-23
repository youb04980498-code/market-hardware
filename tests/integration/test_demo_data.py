"""The data platform demonstration (steps 12 to 18) runs end to end, so it cannot break silently before the defence.

Read-only: no service is stopped and nothing is written (the Kafka outage of part 5 is not run here).
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / 'scripts'))
import demo_data


def test_data_demo_runs_every_part_read_only():
    result = demo_data.Demo(auto=True).run()
    assert result['clicks'][1] >= result['clicks'][0] > 0
    assert set(result['idle_engines']) == {'lakehouse-batch', 'lakehouse-sql', 'reverse-etl'}
    assert 'PASS' in result['contracts']
    assert result['replay_refused'] is True
    assert result['bestsellers'], 'the shop serves the best sellers written back by the reverse ETL'
    assert 'outage_orders' not in result
