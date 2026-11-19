"""Step 12 measurements: what compute costs when it runs, and what it costs when it does not.

- always-on engines (docker stats): memory and CPU of the streaming containers and of MinIO;
- one on-demand batch run (docker compose --profile batch run): duration, peak memory and CPU,
  sampled every 2 s, plus the job's own JSON summary; after the run, the container no longer exists.

Usage (repository root, platform running):
    python scripts/benchmark-decoupling.py [--label after] [--force]
Writes docs/evidence/etape12-stockage-calcul/decoupling-<label>.json.
"""
import argparse
import json
import platform
import subprocess
import sys
import threading
import time
from datetime import UTC, datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
EVIDENCE = ROOT / 'docs/evidence/etape12-stockage-calcul'
ALWAYS_ON = ['analytics-worker', 'clickstream-worker', 'minio', 'analytics']
NAME = 'lakehouse-batch-benchmark'
UNITS = {'B': 1 / 2**20, 'KiB': 1 / 1024, 'MiB': 1, 'GiB': 1024}


def mib(text):
    value = text.strip().split('/')[0].strip()
    for unit in sorted(UNITS, key=len, reverse=True):
        if value.endswith(unit):
            return round(float(value[:-len(unit)]) * UNITS[unit], 1)
    return None


def stats(names):
    out = subprocess.run(['docker', 'stats', '--no-stream', '--format', '{{.Name}}|{{.MemUsage}}|{{.CPUPerc}}',
                          *names], capture_output=True, text=True, check=False).stdout
    rows = {}
    for line in out.splitlines():
        name, memory, cpu = line.split('|')
        rows[name] = {'memory_mib': mib(memory), 'cpu_percent': float(cpu.rstrip('%') or 0)}
    return rows


def always_on():
    names = [f'market-hardware-{service}-1' for service in ALWAYS_ON]
    running = subprocess.run(['docker', 'ps', '--format', '{{.Names}}'], capture_output=True, text=True,
                             check=False).stdout.split()
    present = [n for n in names if n in running]
    return {name.removeprefix('market-hardware-').removesuffix('-1'): row for name, row in stats(present).items()}


def run_batch(force):
    samples, done = [], threading.Event()
    command = ['docker', 'compose', '--profile', 'batch', 'run', '--rm', '--name', NAME, 'lakehouse-batch']
    began = time.monotonic()
    process = subprocess.Popen([*command, *(['--force'] if force else [])], cwd=ROOT, stdout=subprocess.PIPE,
                               stderr=subprocess.STDOUT, text=True, encoding='utf-8', errors='replace')

    def sample():
        while not done.is_set():
            row = stats([NAME]).get(NAME)
            if row:
                samples.append({'t': round(time.monotonic() - began, 1), **row})
            time.sleep(2)

    sampler = threading.Thread(target=sample, daemon=True)
    sampler.start()
    output = process.stdout.read()
    process.wait()
    done.set()
    sampler.join()
    summary = next((json.loads(line) for line in reversed(output.splitlines())
                    if line.startswith('{') and '"status"' in line), {'status': 'NO_SUMMARY'})
    memory = [s['memory_mib'] for s in samples if s['memory_mib'] is not None]
    return {'exit_code': process.returncode, 'wall_seconds': round(time.monotonic() - began, 1), 'summary': summary,
            'peak_memory_mib': max(memory, default=None), 'mean_cpu_percent':
                round(sum(s['cpu_percent'] for s in samples) / len(samples), 1) if samples else None,
            'samples': samples}


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument('--label', default='after')
    parser.add_argument('--force', action='store_true')
    args = parser.parse_args(argv)
    result = {'measured_at': datetime.now(UTC).isoformat(), 'host': platform.platform(),
              'always_on_before_batch': always_on()}
    result['batch_run'] = run_batch(args.force)
    still = subprocess.run(['docker', 'ps', '-a', '--filter', f'name={NAME}', '--format', '{{.Names}}'],
                           capture_output=True, text=True, check=False).stdout.split()
    result['batch_container_after_run'] = still or 'none (removed: no memory, no CPU)'
    result['always_on_after_batch'] = always_on()
    EVIDENCE.mkdir(parents=True, exist_ok=True)
    target = EVIDENCE / f'decoupling-{args.label}.json'
    target.write_text(json.dumps(result, indent=2) + '\n', encoding='utf-8', newline='\n')
    brief = {k: v for k, v in result['batch_run'].items() if k != 'samples'}
    print(json.dumps({'always_on': result['always_on_before_batch'], 'batch': brief}, indent=2))
    return 0 if result['batch_run']['exit_code'] == 0 else 1


if __name__ == '__main__':
    sys.exit(main())
