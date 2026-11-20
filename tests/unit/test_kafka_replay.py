"""Step 16: a Kafka replay is refused rather than silently partial, and never targets the live lakehouse."""
import json

import pytest

from market_lakehouse import replay


def test_complete_log_is_accepted():
    replay.check_complete({'market.orders.v1': {0: (0, 22623)}, 'market.auth.v1': {0: (0, 0)}})


def test_log_truncated_by_retention_is_refused():
    # Retention deleted offsets 0..4999 of one partition: the rebuilt tables would miss them.
    marks = {'market.orders.v1': {0: (0, 22623)}, 'market.payments.v1': {0: (5000, 8831)}}
    with pytest.raises(RuntimeError, match=replay.TRUNCATED):
        replay.check_complete(marks)


@pytest.mark.parametrize('target', ['market-lakehouse', '', None])
def test_live_bucket_is_never_a_replay_target(target):
    with pytest.raises(RuntimeError, match=replay.TARGET_IS_LIVE):
        replay.check_target(target, 'market-lakehouse')


def test_replay_target_is_accepted():
    replay.check_target('market-replay-1', 'market-lakehouse')


def test_chunks_cover_every_offset_once_from_zero():
    marks = {'market.orders.v1': {0: (0, 12)}, 'market.auth.v1': {0: (0, 0)}}
    ranges = list(replay.chunks(marks, 5))
    assert ranges == [('market.orders.v1', 0, 0, 5), ('market.orders.v1', 0, 5, 10), ('market.orders.v1', 0, 10, 12)]


def test_processing_time_fields_are_not_compared():
    assert set(replay.PROCESSING_TIME_COLUMNS) == {'ingested_at', 'late'}


def test_refusal_is_reported_before_any_read(monkeypatch, capsys):
    monkeypatch.setattr(replay, 'bucket', lambda: 'market-lakehouse')
    monkeypatch.setattr(replay, 'watermarks', lambda topics, bootstrap: {'market.orders.v1': {0: (17, 40)}})
    monkeypatch.setattr(replay, 'read_range', lambda *a: pytest.fail('nothing is read from a truncated log'))
    monkeypatch.setattr(replay, 'env', dict)
    assert replay.main(['--target-bucket', 'market-replay-1']) == 1
    assert json.loads(capsys.readouterr().out) == {'status': 'REFUSED', 'error': replay.TRUNCATED}
