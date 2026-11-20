"""Step 15: the batch refuses a memory budget that leaves no room for what its heap does not cover."""
import pytest

from market_lakehouse import batch


@pytest.mark.parametrize('submit_args,expected', [
    ('--driver-memory 1500m pyspark-shell', 1500),
    ('--driver-memory 2g pyspark-shell', 2048),
    ('--driver-memory=2G pyspark-shell', 2048),
    ('--driver-memory 1536 pyspark-shell', 1536),     # no unit: MiB, as spark-submit reads it
    ('pyspark-shell', None),
    (None, None),
    ('--driver-memory 1.5g pyspark-shell', None),     # not a size spark-submit accepts: not guessed
])
def test_driver_heap(submit_args, expected):
    assert batch.driver_heap_mib(submit_args) == expected


def test_container_limit(tmp_path):
    limited, unlimited = tmp_path / 'limited', tmp_path / 'unlimited'
    limited.write_text('4294967296\n')
    unlimited.write_text('max\n')
    assert batch.container_limit_mib(str(limited)) == 4096
    assert batch.container_limit_mib(str(unlimited)) is None
    assert batch.container_limit_mib(str(tmp_path / 'absent')) is None


def test_measured_budget_is_accepted():
    batch.check_memory_budget(heap=1500, limit=4096)


def test_former_budget_that_reached_the_limit_is_refused():
    # 2 GiB of heap under a 4 GiB limit: the configuration measured at 4 096 MiB, its limit.
    with pytest.raises(RuntimeError, match=batch.BUDGET_ERROR):
        batch.check_memory_budget(heap=2048, limit=4096)


def test_budget_is_not_checked_without_a_limit_or_a_heap():
    batch.check_memory_budget(heap=8192, limit=None)
    batch.check_memory_budget(heap=None, limit=1024)


def test_refused_budget_stops_before_any_work(monkeypatch, capsys):
    monkeypatch.setenv('PYSPARK_SUBMIT_ARGS', '--driver-memory 2g pyspark-shell')
    monkeypatch.setattr(batch, 'container_limit_mib', lambda: 4096)
    monkeypatch.setattr(batch, 'env', dict)
    monkeypatch.setattr(batch, 'writer_lock', lambda *a: pytest.fail('the lock must not be taken'))
    monkeypatch.setattr(batch, 'status', lambda *a, **k: pytest.fail('no status is written'))
    assert batch.main([]) == 1
    assert '"BATCH_MEMORY_BUDGET_TOO_SMALL"' in capsys.readouterr().out
