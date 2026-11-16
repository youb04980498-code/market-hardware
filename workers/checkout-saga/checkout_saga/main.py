import argparse
import logging
import os
import time

from market_common.common import RemoteError, remote, transaction
from orders_service.services.saga import drive

LOG = logging.getLogger('saga')


def main():
    os.environ['COMMERCE_PROCESS'] = 'worker'
    parser = argparse.ArgumentParser()
    parser.add_argument('--once', action='store_true')
    parser.add_argument('--order-id', type=int)
    args = parser.parse_args()
    logging.basicConfig(level=logging.INFO)
    iteration = 0
    while True:
        try:
            drive(args.order_id, 20)
            if args.once:
                return
            if iteration % 5 == 0:
                # Expired reservations, refunds to reconcile, and due logistics steps (simulated warehouse
                # and carrier, step 5) with their pending order notifications.
                for target, path in [('inventory', '/internal/expire'), ('payments', '/internal/reconcile-refunds'),
                                     ('inventory', '/internal/logistics/tick')]:
                    try:
                        remote('orders', target, 'POST', path)
                    except RemoteError:
                        LOG.warning('Maintenance temporarily unavailable: %s', target)
            with transaction('orders') as conn:
                # Dedicated own-schema heartbeat avoids cross-service monitoring reads.
                conn.execute("SELECT set_config('application_name','market-saga',true)")
            PathHeartbeat.write()
        except Exception as exc:  # noqa: BLE001 -- process recovery loop
            LOG.error('Saga cycle failed: %s', type(exc).__name__)
            if args.once:
                raise SystemExit(1) from None
        iteration += 1
        time.sleep(1)


class PathHeartbeat:
    @staticmethod
    def write():
        from pathlib import Path
        Path('/tmp/saga-heartbeat').write_text(str(time.time()))


if __name__ == '__main__':
    main()
