"""Cost of published product images (step 11c), measured through the real gateway.

- media bucket: object count and size (MinIO root account, read-only listing);
- image delivery: sequential GETs of distinct published images through Traefik /media/;
- catalogue list query: the same GraphQL page with and without the `images` field, payload and latency.
  The catalogue response cache (step 6b) is bypassed by a distinct minimum price per call (1..40 cents,
  below every price), so both variants measure the service, not Redis.

Usage (repository root, platform running, images published):
    python scripts/benchmark-media.py
"""
import json
import platform
import statistics
import sys
import time
from datetime import UTC, datetime
from pathlib import Path

import httpx
from dotenv import dotenv_values
from minio import Minio

ROOT = Path(__file__).resolve().parents[1]
EVIDENCE = ROOT / 'docs/evidence/etape11-images'
GATEWAY = 'http://127.0.0.1:8080'
FIELDS = 'productId sku name brand category priceCents currency active attributes'
ROUNDS = 40
IMAGES = 300


def percentile(values, q):
    ordered = sorted(values)
    return round(ordered[min(len(ordered) - 1, int(q * len(ordered)))], 2)


def summary(durations):
    return {'n': len(durations), 'p50_ms': percentile(durations, 0.5), 'p95_ms': percentile(durations, 0.95),
            'mean_ms': round(statistics.mean(durations), 2)}


def list_query(http, with_images, round_):
    fields = FIELDS + (' images{url alt width height}' if with_images else '')
    # minPriceCents = round_ cents: same items (every price is higher), a distinct cache key per call.
    query = (f'query($p:Int){{products(page:1,pageSize:24,minPriceCents:$p){{items{{{fields}}} total}}}}')
    started = time.perf_counter()
    response = http.post('/graphql', json={'query': query, 'variables': {'p': round_}})
    elapsed = (time.perf_counter() - started) * 1000
    response.raise_for_status()
    assert not response.json().get('errors')
    return elapsed, len(response.content)


def main():
    env = dotenv_values(ROOT / '.env')
    store = Minio('127.0.0.1:9000', access_key=env['MINIO_ROOT_USER'], secret_key=env['MINIO_ROOT_PASSWORD'],
                  secure=False)
    objects = list(store.list_objects('catalog-media', prefix='products/', recursive=True))
    result = {'measured_at': datetime.now(UTC).isoformat(), 'host': platform.platform(),
              'bucket': {'objects': len(objects), 'bytes': sum(o.size for o in objects),
                         'mean_bytes': round(statistics.mean(o.size for o in objects))}}
    with httpx.Client(base_url=GATEWAY, trust_env=False, timeout=30) as http:
        urls = [f'/media/{o.object_name}' for o in objects[:IMAGES]]
        durations, sizes = [], []
        for url in urls:
            started = time.perf_counter()
            response = http.get(url)
            durations.append((time.perf_counter() - started) * 1000)
            assert response.status_code == 200 and response.headers['content-type'].startswith('image/')
            sizes.append(len(response.content))
        result['image_delivery'] = {**summary(durations), 'mean_bytes': round(statistics.mean(sizes))}
        for label, with_images in (('list_without_images', False), ('list_with_images', True)):
            list_query(http, with_images, 0)  # warm-up
        runs = {'list_without_images': [], 'list_with_images': []}
        payload = {}
        for round_ in range(ROUNDS):  # alternate A/B to share the machine's noise
            for label, with_images in (('list_without_images', False), ('list_with_images', True)):
                elapsed, size = list_query(http, with_images, round_ + 1)
                runs[label].append(elapsed)
                payload[label] = size
        for label, durations in runs.items():
            result[label] = {**summary(durations), 'payload_bytes': payload[label]}
    EVIDENCE.mkdir(parents=True, exist_ok=True)
    (EVIDENCE / 'media-benchmark.json').write_text(json.dumps(result, indent=2) + '\n', encoding='utf-8',
                                                   newline='\n')
    print(json.dumps(result, indent=2))
    return 0


if __name__ == '__main__':
    sys.exit(main())
