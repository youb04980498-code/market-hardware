"""Step 23: the assistant's rule-based reading must not regress on the annotated benches (no LLM needed).

- data/ai/eval/assistant_cases.jsonl (60 sentences): the rules were tuned on it; every field must stay right.
- data/ai/eval/assistant_holdout.jsonl (20 sentences): control set, never used to tune; measured on 15/12/2026 at
  98 % of fields with one invention (H18, a manipulation trap). It may not get worse.
"""
import importlib.util
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
spec = importlib.util.spec_from_file_location('eval_pc_assistant', ROOT / 'scripts/eval-pc-assistant.py')
bench = importlib.util.module_from_spec(spec)
spec.loader.exec_module(bench)


@pytest.mark.parametrize(('cases', 'min_accuracy', 'max_inventions'), [
    ('assistant_cases.jsonl', 1.0, 0),
    ('assistant_holdout.jsonl', 0.98, 1),
])
def test_rules_do_not_regress(cases, min_accuracy, max_inventions):
    loaded = bench.load_cases(ROOT / 'data/ai/eval' / cases)
    result = bench.score(loaded, bench.rules_readings(loaded))
    failures = [(f['id'], f['field'], f['kind'], f['expected'], f['got']) for f in result['failures']]
    assert result['field_accuracy'] >= min_accuracy, failures
    assert result['inventions'] <= max_inventions, failures


def test_benches_are_well_formed():
    for name in ('assistant_cases.jsonl', 'assistant_holdout.jsonl'):
        cases = bench.load_cases(ROOT / 'data/ai/eval' / name)
        assert len({c['id'] for c in cases}) == len(cases)
        assert all(set(c['expected']) == set(bench.FIELDS) for c in cases)
        assert {c['family'] for c in cases} == {'simple', 'varied', 'missing', 'ambiguous', 'injection'}


def test_scoring_counts_an_invention_separately_from_a_miss():
    cases = [{'id': 'X', 'family': 'missing', 'message': '', 'expected': dict.fromkeys(bench.FIELDS)}]
    invented = bench.score(cases, {'X': {**dict.fromkeys(bench.FIELDS), 'budget_euros': 1000}})
    assert invented['inventions'] == 1 and invented['missed'] == 0
