"""Step 22b measurement: the PC assistant (POST /api/ai/chat) on French requests, through the gateway.

For each sentence: constraints understood (compared with the expected ones), status, total within budget, who read
the request (llm or rules), who wrote the explanation, and the LLM times. With --with-llm-down, Ollama is stopped
for a second pass (the rule-based parser must take over), then started again. Read-only: nothing is ordered.

    python scripts/benchmark-pc-assistant.py --with-llm-down --out docs/evidence/etape22-pc-builder/assistant.json
"""
import argparse
import json
import statistics
import subprocess
import sys
import time
from datetime import UTC, datetime
from pathlib import Path

import httpx
from dotenv import dotenv_values

ROOT = Path(__file__).resolve().parents[1]
BASE = 'http://127.0.0.1:8080'
CASES = [
    ('Compose un PC gaming complet, compatible, disponible et à moins de 1 200 €, pour jouer en 1440p, avec 32 Go de RAM',
     {'budget_euros': 1200, 'usage': 'gaming', 'min_ram_gb': 32}),
    ('Je veux un ordi pour faire du montage vidéo, budget 2000 euros, processeur AMD et 2 To de stockage',
     {'budget_euros': 2000, 'usage': 'creation', 'min_storage_gb': 2000, 'cpu_brand': 'AMD'}),
    ('PC pour jouer à 800€', {'budget_euros': 800, 'usage': 'gaming'}),
    ('Un PC de bureautique pour 500 euros avec un processeur Intel', {'budget_euros': 500, 'usage': 'office',
                                                                       'cpu_brand': 'Intel'}),
    ('Une config pour streamer et faire de la 3D, 1 500 €, 64 Go de RAM', {'budget_euros': 1500, 'usage': 'creation',
                                                                            'min_ram_gb': 64}),
    ('un petit pc de bureau pas cher pour mes parents', {'budget_euros': None, 'usage': 'office'}),
    ('PC gamer 300 euros', {'budget_euros': 300, 'usage': 'gaming'}),
]


def run(headers):
    rows = []
    for message, expected in CASES:
        started = time.perf_counter()
        response = httpx.post(BASE + '/api/ai/chat', json={'message': message}, headers=headers, timeout=300,
                              trust_env=False)
        body = response.json()
        understood = {key: body['constraints'].get(key) for key in expected}
        build = body.get('build') or {}
        rows.append({'message': message, 'http': response.status_code, 'status': body['status'],
                     'constraints_ok': understood == expected, 'expected': expected, 'understood': understood,
                     'constraints_source': body['constraints_source'], 'explanation_source': body['explanation_source'],
                     'total_cents': build.get('total_cents'), 'budget_cents': build.get('budget_cents'),
                     'within_budget': build.get('total_cents') is None or build['total_cents'] <= build['budget_cents'],
                     'llm_seconds': body['llm_seconds'], 'seconds': round(time.perf_counter() - started, 1),
                     'reply': body['reply']})
    return rows


def summary(rows):
    return {'requests': len(rows), 'constraints_ok': sum(r['constraints_ok'] for r in rows),
            'never_over_budget': all(r['within_budget'] for r in rows),
            'statuses': {s: sum(r['status'] == s for r in rows) for s in {r['status'] for r in rows}},
            'explained_by_llm': sum(r['explanation_source'] == 'llm' for r in rows),
            'seconds': {'median': statistics.median(r['seconds'] for r in rows), 'max': max(r['seconds'] for r in rows)}}


def main():
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument('--with-llm-down', action='store_true')
    parser.add_argument('--out', type=Path)
    args = parser.parse_args()
    config = dotenv_values(ROOT / '.env')
    token = httpx.post(BASE + '/api/auth/login', json={'username': config['DEV_CUSTOMER_EMAIL'],
                       'password': config['DEV_CUSTOMER_PASSWORD']}, timeout=30, trust_env=False).json()['access_token']
    headers = {'Authorization': 'Bearer ' + token}
    result = {'measured_at': datetime.now(UTC).isoformat(timespec='seconds'), 'model': 'qwen2.5:1.5b (CPU)'}
    rows = run(headers)
    result['with_llm'] = {**summary(rows), 'cases': rows}
    if args.with_llm_down:
        subprocess.run(['docker', 'compose', '--profile', 'ai', 'stop', 'ollama'], cwd=ROOT, check=True,
                       capture_output=True)
        try:
            rows = run(headers)
        finally:
            subprocess.run(['docker', 'compose', '--profile', 'ai', 'start', 'ollama'], cwd=ROOT, check=True,
                           capture_output=True)
        result['llm_down'] = {**summary(rows), 'cases': rows}
    text = json.dumps(result, indent=2, ensure_ascii=False)
    print(text)
    if args.out:
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text(text + '\n', encoding='utf-8', newline='\n')
    return 0


if __name__ == '__main__':
    sys.exit(main())
