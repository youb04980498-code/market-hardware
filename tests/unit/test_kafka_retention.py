"""Step 16: the log a replay needs is kept, and moved to the volume without loss."""
import importlib.util
import io
import tarfile
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]


def load(name):
    spec = importlib.util.spec_from_file_location(name.replace('-', '_'), ROOT / 'scripts' / f'{name}.py')
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


retention = load('configure-kafka-retention')
migration = load('migrate-kafka-log-dir')


@pytest.mark.parametrize('topic', ['market.auth.v1', 'market.orders.v1', 'market.inventory.v1', 'market.payments.v1'])
def test_business_topics_are_kept_without_limit(topic):
    # The replayable source of truth of the stream-owned tables (Kappa): never deleted by the broker.
    assert retention.POLICIES[topic] == {'retention.ms': '-1', 'retention.bytes': '-1'}


def test_every_streamed_topic_has_an_explicit_policy():
    from market_analytics.config import TOPICS
    assert set(TOPICS) | {'market.clickstream.v1'} == set(retention.POLICIES)


def test_clicks_are_bounded_in_time_and_size():
    policy = retention.POLICIES['market.clickstream.v1']
    assert int(policy['retention.ms']) == 30 * 24 * 3600 * 1000
    assert 0 < int(policy['retention.bytes']) <= 5 * 2**30


def test_config_argument_format():
    assert retention.config_arg({'retention.ms': '-1', 'retention.bytes': '-1'}) == 'retention.bytes=-1,retention.ms=-1'


def tar_of(files):
    buffer = io.BytesIO()
    with tarfile.open(fileobj=buffer, mode='w') as archive:
        for name, content in files.items():
            info = tarfile.TarInfo('kafka-logs/' + name)
            info.size = len(content)
            archive.addfile(info, io.BytesIO(content))
    return buffer.getvalue()


def test_backup_digests_name_files_relative_to_the_log_directory(tmp_path):
    backup = tmp_path / 'backup.tar'
    backup.write_bytes(tar_of({'meta.properties': b'node.id=1', 'market.orders.v1-0/00.log': b'abc'}))
    assert migration.backup_digests(backup) == {
        'meta.properties': migration.hashlib.md5(b'node.id=1').hexdigest(),
        'market.orders.v1-0/00.log': migration.hashlib.md5(b'abc').hexdigest()}


def test_a_copy_missing_one_segment_is_detected(tmp_path, monkeypatch):
    backup = tmp_path / 'backup.tar'
    backup.write_bytes(tar_of({'meta.properties': b'node.id=1', 'market.orders.v1-0/00.log': b'abc'}))
    copied = 'd41d8cd98f00b204e9800998ecf8427e  ./meta.properties\n'
    monkeypatch.setattr(migration, 'helper', lambda script, stdin=None: copied)
    assert migration.volume_digests() != migration.backup_digests(backup)
