"""Step 16 (ADR 0023): explicit retention per Kafka topic, so that the log a replay needs is kept.

Business event topics are the replayable source of truth of the stream-owned tables (Kappa): kept without
time or size limit (about 47 MB for 68 000 events). Clicks are high-volume and their history is in the lake
(raw/clickstream): bounded to 30 days and 5 GiB. Without this, the broker default deletes everything after
7 days and a full replay becomes impossible (market_lakehouse.replay refuses it: KAFKA_LOG_TRUNCATED).

Idempotent: creates missing topics with their policy, sets the policy on existing ones, then prints what
the broker reports. Usage (repository root, Kafka running): python scripts/configure-kafka-retention.py
"""
import subprocess
import sys

BIN = '/opt/kafka/bin'
SERVER = 'localhost:19092'
UNLIMITED = {'retention.ms': '-1', 'retention.bytes': '-1'}
POLICIES = {
    'market.auth.v1': UNLIMITED,
    'market.orders.v1': UNLIMITED,
    'market.inventory.v1': UNLIMITED,
    'market.payments.v1': UNLIMITED,
    'market.clickstream.v1': {'retention.ms': str(30 * 24 * 3600 * 1000), 'retention.bytes': str(5 * 2**30)},
}


def kafka(*args):
    command = ['docker', 'compose', 'exec', '-T', 'kafka', f'{BIN}/{args[0]}', '--bootstrap-server', SERVER, *args[1:]]
    result = subprocess.run(command, capture_output=True, text=True, check=False)
    if result.returncode != 0:
        raise SystemExit(f'{args[0]} failed: {result.stderr.strip()[:300]}')
    return result.stdout


def config_arg(policy):
    return ','.join(f'{key}={value}' for key, value in sorted(policy.items()))


def main():
    for topic, policy in POLICIES.items():
        kafka('kafka-topics.sh', '--create', '--if-not-exists', '--topic', topic, '--partitions', '1',
              '--replication-factor', '1', *[arg for item in policy.items() for arg in ('--config', '='.join(item))])
        kafka('kafka-configs.sh', '--alter', '--entity-type', 'topics', '--entity-name', topic,
              '--add-config', config_arg(policy))
        described = kafka('kafka-configs.sh', '--describe', '--entity-type', 'topics', '--entity-name', topic)
        applied = {key: value for key, value in (part.split('=', 1) for part in described.replace(',', ' ').split()
                                                 if '=' in part) if key in policy}
        if applied != policy:
            raise SystemExit(f'{topic}: retention not applied ({applied})')
        print(f'{topic}: {config_arg(policy)}')
    return 0


if __name__ == '__main__':
    sys.exit(main())
