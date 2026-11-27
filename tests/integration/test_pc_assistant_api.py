"""Step 22b end to end: POST /api/ai/chat through the gateway, with Ollama (profile ai) or its rule fallback.

Whatever reads the request (Qwen or the rules), the answer never invents a budget, the parts come from the
solver and the figures of the reply are the build's. Read-only: nothing is reserved or ordered.
"""
from pathlib import Path

import httpx
import pytest
from dotenv import dotenv_values

ROOT = Path(__file__).resolve().parents[2]
BASE = 'http://127.0.0.1:8080'
CONFIG = dotenv_values(ROOT / '.env')


@pytest.fixture(scope='module')
def headers():
    token = httpx.post(BASE + '/api/auth/login', json={'username': CONFIG['DEV_CUSTOMER_EMAIL'],
                       'password': CONFIG['DEV_CUSTOMER_PASSWORD']}, timeout=30, trust_env=False).json()['access_token']
    return {'Authorization': 'Bearer ' + token}


def ask(headers, message, context=None):
    response = httpx.post(BASE + '/api/ai/chat', json={'message': message, 'context': context}, headers=headers,
                          timeout=300, trust_env=False)
    assert response.status_code == 200, response.text
    return response.json()


def money(cents):
    euros, rest = divmod(cents, 100)
    return f'{euros:,}'.replace(',', ' ') + f',{rest:02d} €'


def test_request_with_a_budget_gets_a_solver_build_and_its_figures(headers):
    answer = ask(headers, 'Un PC pour jouer à 800 € avec 16 Go de RAM')
    assert answer['constraints']['budget_euros'] == 800 and answer['constraints']['usage'] == 'gaming'
    build = answer['build']
    assert answer['status'] == 'BUILD' and build['total_cents'] <= 80_000
    assert money(build['total_cents']) in answer['reply'] and money(build['remaining_cents']) in answer['reply']
    assert '€' not in answer['reply'].split('\n\n')[0] or answer['explanation_source'] == 'template'


def test_no_budget_means_a_question_not_a_guess(headers):
    answer = ask(headers, 'un petit pc de bureau pas cher pour mes parents')
    assert answer['status'] == 'needs_information' and answer['build'] is None
    assert answer['constraints']['budget_euros'] is None and 'budget' in answer['reply']


def test_follow_up_uses_the_previous_constraints(headers):
    first = ask(headers, 'un PC de bureautique')
    second = ask(headers, 'avec un budget de 600 euros', first['constraints'])
    assert second['constraints']['usage'] == 'office' and second['constraints']['budget_euros'] == 600
    assert second['status'] == 'BUILD' and second['build']['total_cents'] <= 60_000


def test_too_small_budget_is_explained_with_its_minimum(headers):
    answer = ask(headers, 'PC gamer 300 euros')
    assert answer['status'] == 'no_feasible_build' and 'Budget minimum' in answer['reply']


def test_tampered_context_is_ignored(headers):
    answer = ask(headers, 'bonjour', {'budget_euros': 'beaucoup', 'usage': 'mining'})
    assert answer['status'] == 'needs_information'


def test_authentication_and_validation(headers):
    assert httpx.post(BASE + '/api/ai/chat', json={'message': 'PC 800 €'}, timeout=30,
                      trust_env=False).status_code == 401
    assert httpx.post(BASE + '/api/ai/chat', json={'message': ''}, headers=headers, timeout=30,
                      trust_env=False).status_code == 422
