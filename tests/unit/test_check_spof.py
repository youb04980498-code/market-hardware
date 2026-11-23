"""Step 17: the static single-point-of-failure rules catch state outside volumes and missing restart policies."""
import importlib.util
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
spec = importlib.util.spec_from_file_location('check_spof', ROOT / 'scripts/check-spof.py')
spof = importlib.util.module_from_spec(spec)
spec.loader.exec_module(spof)


def volume(target, source='data'):
    return {'type': 'volume', 'source': source, 'target': target}


def config(**services):
    return {'services': {name: {'restart': 'unless-stopped', **service} for name, service in services.items()}}


def codes(cfg):
    return [(code, service) for code, service, _ in spof.findings(cfg)]


def test_kafka_log_left_in_the_container_layer_is_refused():
    # The step 16 defect: a volume mounted on /var/lib/kafka/data, the broker writing to its default /tmp/kafka-logs.
    cfg = config(kafka={'image': 'apache/kafka:4.1.2', 'volumes': [volume('/var/lib/kafka/data')]})
    assert codes(cfg) == [('STATE_OUTSIDE_VOLUME', 'kafka')]


def test_kafka_log_on_its_volume_is_accepted():
    cfg = config(kafka={'image': 'apache/kafka:4.1.2', 'environment': {'KAFKA_LOG_DIRS': '/var/lib/kafka/data'},
                        'volumes': [volume('/var/lib/kafka/data')]})
    assert codes(cfg) == []


def test_database_without_any_volume_is_refused_even_pinned_by_digest():
    cfg = config(**{'unopim-pgsql': {'image': 'postgres@sha256:f4610795587492cd'}})
    assert codes(cfg) == [('STATE_OUTSIDE_VOLUME', 'unopim-pgsql')]


def test_parent_mount_and_bind_mount_cover_the_data_directory():
    cfg = config(mongo={'image': 'mongo:7', 'volumes': [volume('/data')]},
                 minio={'image': 'market-hardware/minio:RELEASE', 'command': ['server', '/data/s3'],
                        'volumes': [{'type': 'bind', 'source': './s3', 'target': '/data/s3'}]})
    assert codes(cfg) == []


def test_flagged_storage_path_is_followed():
    cfg = config(alertmanager={'image': 'prom/alertmanager:v0.28.1', 'command': ['--storage.path=/state'],
                               'volumes': [volume('/alertmanager')]})
    assert codes(cfg) == [('STATE_OUTSIDE_VOLUME', 'alertmanager')]


def test_long_running_service_without_restart_policy_is_refused():
    cfg = config(orders={'image': 'market-hardware/orders:local', 'restart': 'no'},
                 **{'lakehouse-batch': {'image': 'market-hardware/analytics-worker:local', 'restart': 'no'},
                    'jaeger-storage-init': {'image': 'postgres:16-alpine', 'restart': 'no'}})
    assert codes(cfg) == [('NO_RESTART_POLICY', 'orders')]   # one-shot helpers are exempt


def test_dependencies_are_network_addresses_only():
    cfg = config(redis={'image': 'redis:7'}, auth={'image': 'auth'}, kafka={'image': 'apache/kafka'},
                 unopim={'image': 'unopim', 'environment': {'CACHE_DRIVER': 'redis', 'REDIS_HOST': 'redis'}},
                 orders={'image': 'orders', 'environment': {'AUTH_URL': 'http://auth:8080', 'NOTE': 'kafka is optional'}},
                 exporter={'image': 'x', 'command': ['--kafka.server=kafka:19092']})
    graph = spof.dependencies(cfg)
    assert graph['unopim'] == {'redis'}            # REDIS_HOST=redis, not CACHE_DRIVER=redis
    assert graph['orders'] == {'auth'}             # a URL, not a word in a sentence
    assert graph['exporter'] == {'kafka'}


def test_blast_radius_follows_dependents_transitively():
    graph = {'postgres': set(), 'orders': {'postgres'}, 'saga': {'orders'}, 'frontend': set()}
    dependents, radius = spof.blast_radius(graph)
    assert dependents['postgres'] == {'orders'}
    assert radius['postgres'] == {'orders', 'saga'}
    assert radius['frontend'] == set()
