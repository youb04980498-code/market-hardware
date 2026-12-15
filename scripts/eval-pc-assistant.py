"""Step 23: test bench of the PC assistant's request reading (data/ai/eval/assistant_cases.jsonl, 60 sentences).

Every sentence is annotated with what it says, and only that: a value where the sentence says nothing is an
invention (the hallucination this bench counts). Readings scored, per field and per family of sentences:
- rules: the rule-based parser alone, after grounding (what answers when no LLM runs; checked in the CI);
- llm_raw / llm_grounded / hybrid, for each model: the model's own JSON, the same after grounding (numbers and
  brands must be written in the message), and the assistant's final reading (sure rules first, LLM for the gaps).

LLM readings run inside the ai-assistant container (Ollama is not published on the host), one model at a time,
with the previous model unloaded; Ollama's memory is sampled during each run.

    python scripts/eval-pc-assistant.py --rules-only
    python scripts/eval-pc-assistant.py --rules-only --cases data/ai/eval/assistant_holdout.jsonl
    python scripts/eval-pc-assistant.py --models qwen2.5:1.5b,qwen2.5:3b,qwen3:1.7b --out docs/evidence/etape23-banc-assistant/results.json
"""
import argparse
import json
import statistics
import subprocess
import sys
import threading
import time
from collections import defaultdict
from datetime import UTC, datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
CASES = ROOT / 'data/ai/eval/assistant_cases.jsonl'
FIELDS = ('budget_euros', 'usage', 'min_ram_gb', 'min_storage_gb', 'cpu_brand')

# Runs in the ai-assistant container: reads the cases on stdin, prints one JSON line per case.
RUNNER = r'''
import json, sys, time
from ai_service.clients import llm
from ai_service.services import assistant as a
cases = json.loads(sys.stdin.readline())
for case in cases:
    message = case['message']
    sure = a.grounded(a.rules(message), message)
    started = time.perf_counter()
    try:
        text, _ = llm.chat(a.EXTRACT, message, schema=a.SCHEMA, max_tokens=120)
        raw = json.loads(text)
        raw = {k: raw.get(k) for k in a.FIELDS}
        error = None
    except Exception as exc:
        raw, error = dict.fromkeys(a.FIELDS), type(exc).__name__
    seconds = time.perf_counter() - started
    guessed = a.grounded(raw, message)
    hybrid = {k: sure[k] if sure[k] is not None else guessed[k] for k in a.FIELDS}
    print(json.dumps({'id': case['id'], 'llm_raw': raw, 'llm_grounded': guessed, 'hybrid': hybrid,
                      'seconds': round(seconds, 2), 'error': error}), flush=True)
'''


def load_cases(path=CASES):
    return [json.loads(line) for line in path.read_text(encoding='utf-8').splitlines() if line.strip()]


def same(expected, got):
    if expected is None or got is None:
        return expected is got
    if isinstance(expected, int | float) and isinstance(got, int | float):
        return round(float(expected), 2) == round(float(got), 2)
    return expected == got


def score(cases, readings):
    """readings: {case id: {field: value}} -> accuracy per field and family, inventions, misses, errors."""
    fields = {f: {'correct': 0, 'invented': 0, 'missed': 0, 'wrong': 0} for f in FIELDS}
    families = defaultdict(lambda: {'sentences': 0, 'fully_correct': 0})
    failures = []
    for case in cases:
        got = readings[case['id']]
        family = families[case['family']]
        family['sentences'] += 1
        ok = True
        for field in FIELDS:
            expected, value = case['expected'][field], got.get(field)
            if same(expected, value):
                fields[field]['correct'] += 1
                continue
            ok = False
            kind = 'invented' if expected is None else 'missed' if value is None else 'wrong'
            fields[field][kind] += 1
            failures.append({'id': case['id'], 'field': field, 'kind': kind, 'expected': expected, 'got': value,
                             'message': case['message']})
        family['fully_correct'] += ok
    total = len(cases) * len(FIELDS)
    return {'field_accuracy': round(sum(f['correct'] for f in fields.values()) / total, 4),
            'sentences_fully_correct': sum(f['fully_correct'] for f in families.values()),
            'sentences': len(cases), 'inventions': sum(f['invented'] for f in fields.values()),
            'missed': sum(f['missed'] for f in fields.values()), 'wrong': sum(f['wrong'] for f in fields.values()),
            'by_field': fields, 'by_family': dict(families), 'failures': failures}


def rules_readings(cases):
    sys.path.insert(0, str(ROOT))
    from ai_service.services import assistant
    return {case['id']: assistant.grounded(assistant.rules(case['message']), case['message']) for case in cases}


class MemorySampler(threading.Thread):
    """Peak memory of the Ollama container while a model runs (docker stats every 2 s)."""

    def __init__(self):
        super().__init__(daemon=True)
        self.peak_mib, self.running = 0.0, True

    def run(self):
        while self.running:
            out = subprocess.run(['docker', 'stats', '--no-stream', '--format', '{{.MemUsage}}', 'market-hardware-ollama-1'],
                                 capture_output=True, text=True, check=False).stdout.split('/')[0].strip()
            value = float(out[:-3]) * (1024 if out.endswith('GiB') else 1) if out[-3:] in ('MiB', 'GiB') else 0.0
            self.peak_mib = max(self.peak_mib, value)
            time.sleep(2)


def ollama(path, body):
    payload = json.dumps(body)
    code = f'import httpx; print(httpx.post("http://ollama:11434{path}", json={payload}, timeout=600).status_code)'
    return subprocess.run(['docker', 'compose', 'exec', '-T', 'ai-assistant', 'python', '-c', code], cwd=ROOT,
                          capture_output=True, text=True, check=False).stdout.strip()


def model_readings(cases, model):
    """(per-case results, seconds list, peak memory MiB) for one model, cold-loaded then warmed once."""
    ollama('/api/generate', {'model': model, 'prompt': 'ok', 'stream': False, 'options': {'num_predict': 1}})
    sampler = MemorySampler()
    sampler.start()
    process = subprocess.run(['docker', 'compose', 'exec', '-T', '-e', f'OLLAMA_MODEL={model}', 'ai-assistant',
                              'python', '-c', RUNNER], cwd=ROOT, capture_output=True, text=True, encoding='utf-8', check=False,
                             input=json.dumps([{'id': c['id'], 'message': c['message']} for c in cases]) + '\n')
    sampler.running = False
    sampler.join()
    ollama('/api/generate', {'model': model, 'keep_alive': 0})  # unload before the next model
    rows = [json.loads(line) for line in process.stdout.splitlines() if line.startswith('{')]
    if len(rows) != len(cases):
        raise SystemExit(f'{model}: {len(rows)} results for {len(cases)} cases\n{process.stderr[-2000:]}')
    return {row['id']: row for row in rows}, round(sampler.peak_mib)


def latency(values):
    values = sorted(values)
    return {'median_s': round(statistics.median(values), 2), 'p95_s': values[max(0, int(len(values) * 0.95) - 1)],
            'max_s': values[-1]}


def compact(result):
    """Summary without the failure list, for printing."""
    return {k: v for k, v in result.items() if k not in ('failures', 'by_field', 'by_family')}


def main():
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument('--cases', type=Path, default=CASES,
                        help='annotated sentences (data/ai/eval/assistant_holdout.jsonl: control set, never used to tune)')
    parser.add_argument('--rules-only', action='store_true')
    parser.add_argument('--models', default='qwen2.5:1.5b')
    parser.add_argument('--out', type=Path)
    args = parser.parse_args()
    cases = load_cases(args.cases)
    result = {'measured_at': datetime.now(UTC).isoformat(timespec='seconds'), 'cases': len(cases),
              'case_file': args.cases.as_posix().split('market-hardware/')[-1],
              'rules': score(cases, rules_readings(cases)), 'models': {}}
    print('rules', json.dumps(compact(result['rules'])))
    if not args.rules_only:
        for model in args.models.split(','):
            rows, peak = model_readings(cases, model)
            seconds = [rows[c['id']]['seconds'] for c in cases]
            entry = {'peak_memory_mib': peak, 'latency': latency(seconds),
                     'errors': sum(1 for r in rows.values() if r['error'])}
            for reading in ('llm_raw', 'llm_grounded', 'hybrid'):
                entry[reading] = score(cases, {cid: row[reading] for cid, row in rows.items()})
            result['models'][model] = entry
            print(model, json.dumps({'peak_memory_mib': peak, 'latency': entry['latency'],
                                     **{r: compact(entry[r]) for r in ('llm_raw', 'llm_grounded', 'hybrid')}}))
    if args.out:
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text(json.dumps(result, indent=2, ensure_ascii=False) + '\n', encoding='utf-8', newline='\n')
    return 0


if __name__ == '__main__':
    sys.exit(main())
