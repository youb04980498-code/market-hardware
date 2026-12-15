"""Step 22b: the LLM interprets and explains, never decides (fake LLM, no infrastructure)."""
import json

import pytest

from ai_service.clients import llm
from ai_service.schemas.build import ChatRequest
from ai_service.services import assistant

BUILD = {'status': 'BUILD', 'usage': 'gaming', 'budget_cents': 120_000, 'total_cents': 117_800,
         'remaining_cents': 2_200, 'warehouse': 'Paris Nord (Paris)', 'adjustments': [],
         'alternatives': [{'total_cents': 37_992}],
         'items': [{'category': 'CPU', 'name': 'Core i7-12700F', 'unit_price_cents': 26_500,
                    'justification': 'Processeur : Score 84/100.'},
                   {'category': 'GPU', 'name': 'Radeon RX 7800 XT', 'unit_price_cents': 49_900,
                    'justification': 'Carte graphique : Score 94/100.'}],
         'compatibility_checks': [{'rule': 'BIOS_VERSION', 'status': 'UNKNOWN', 'evidence': 'BIOS inconnu'}]}


def fake_llm(monkeypatch, extraction=None, explanation='', down=False):
    calls = []

    def chat(system, user, schema=None, max_tokens=400):
        calls.append(schema is not None)
        if down:
            raise llm.LlmUnavailable('LLM_UNAVAILABLE')
        return (json.dumps(extraction) if schema is not None else explanation), 1.5

    monkeypatch.setattr(assistant.llm, 'chat', chat)
    return calls


def extraction(**values):
    return {**dict.fromkeys(assistant.FIELDS), **values}


@pytest.mark.parametrize(('message', 'expected'), [
    ('PC gaming à moins de 1 200 €, 32 Go de RAM', {1200, 32}),
    ('budget 1.500 euros', {1500}),
    ('environ 1,2k', {1200}),
    ('2 To de stockage', {2}),
])
def test_numbers_written_in_the_message(message, expected):
    assert expected <= assistant.numbers(message)


def test_the_rules_decide_and_the_llm_only_suggests(monkeypatch):
    fake_llm(monkeypatch, extraction(budget_euros=1200, usage='gaming', min_ram_gb=32))
    constraints, suggestions, seconds = assistant.extract('Quel PC pour 1 200 € avec 32 Go de RAM ?')
    assert constraints['budget_euros'] == 1200 and constraints['min_ram_gb'] == 32  # read by the rules
    assert constraints['usage'] is None  # the message names no usage: never applied from the LLM
    assert suggestions == {'usage': 'gaming'} and seconds == 1.5


def test_an_invented_budget_is_dropped(monkeypatch):
    fake_llm(monkeypatch, extraction(budget_euros=1500, usage='office'))
    constraints, suggestions, _ = assistant.extract('un petit pc de bureau pas cher pour mes parents')
    assert constraints['budget_euros'] is None and 'budget_euros' not in suggestions
    assert constraints['usage'] == 'office'


def test_invented_capacities_are_dropped_but_terabytes_are_understood(monkeypatch):
    fake_llm(monkeypatch, extraction(budget_euros=2000, min_ram_gb=64, min_storage_gb=2000))
    constraints, _, _ = assistant.extract('montage vidéo, 2000 euros, 2 To de stockage')
    assert constraints['min_ram_gb'] is None and constraints['min_storage_gb'] == 2000


def test_rules_take_over_when_the_llm_is_down(monkeypatch):
    fake_llm(monkeypatch, down=True)
    constraints, suggestions, seconds = assistant.extract('PC pour jouer, budget 800 €, processeur AMD, 32 Go de RAM, 1 To')
    assert suggestions == {} and seconds is None
    assert constraints == {'budget_euros': 800, 'usage': 'gaming', 'min_ram_gb': 32, 'min_storage_gb': 1000,
                           'cpu_brand': 'AMD'}


def test_without_budget_the_assistant_asks_and_never_builds(monkeypatch):
    fake_llm(monkeypatch, extraction(usage='gaming'))
    monkeypatch.setattr(assistant.builds, 'build', lambda body: pytest.fail('must not build without a budget'))
    result = assistant.chat(ChatRequest(message='un pc pour jouer'))
    assert result['status'] == 'needs_information' and 'budget' in result['reply'] and result['build'] is None


def test_follow_up_keeps_the_previous_constraints(monkeypatch):
    fake_llm(monkeypatch, extraction(min_ram_gb=32))
    seen = {}
    monkeypatch.setattr(assistant.builds, 'build', lambda body: seen.setdefault('body', body) and {**BUILD})
    monkeypatch.setattr(assistant, 'explain', lambda build: ('ok', 'template', 0.0))
    result = assistant.chat(ChatRequest(message='et avec 32 Go ?', context={'budget_euros': 1200, 'usage': 'gaming'}))
    body = seen['body']
    assert body.budget_cents == 120_000 and body.usage == 'gaming' and body.requirements.min_ram_gb == 32
    assert result['constraints']['budget_euros'] == 1200


def test_tampered_context_is_ignored(monkeypatch):
    fake_llm(monkeypatch, extraction())
    result = assistant.chat(ChatRequest(message='bonjour', context={'budget_euros': 'beaucoup', 'usage': 'mining'}))
    assert result['status'] == 'needs_information' and result['constraints']['usage'] is None


BUILD['items'].append({'category': 'RAM', 'name': 'Vengeance 32GB DDR5', 'unit_price_cents': 9_900,
                       'justification': 'Mémoire : 32 Go DDR5.'})
BUILD['items'][0]['justification'] = 'Processeur : Score processeur 84/100, socket LGA1700.'
BUILD['items'][1]['justification'] = 'Carte graphique : Score graphique 94/100, 320 mm.'


def test_llm_reasons_are_added_to_the_deterministic_summary(monkeypatch):
    fake_llm(monkeypatch, explanation='Le Core i7-12700F et la Radeon RX 7800 XT sont faits pour le jeu.')
    reply, source, _ = assistant.explain(BUILD)
    assert source == 'llm' and reply.startswith('Le Core i7-12700F')
    assert '1\u202f178,00 €' in reply and '22,00 €' in reply  # figures from the summary only


@pytest.mark.parametrize('invented', ['Elle coûte peu.', 'Pour 999 € seulement.', 'Comptez 144 fps en 1440p.',
                                      'Le prix est imbattable.'])
def test_reasons_mentioning_prices_or_frame_rates_are_rejected(monkeypatch, invented):
    fake_llm(monkeypatch, explanation=invented)
    reply, source, _ = assistant.explain(BUILD)
    assert source == 'template' and invented not in reply


def test_the_llm_never_receives_an_amount(monkeypatch):
    seen = []
    monkeypatch.setattr(assistant.llm, 'chat', lambda system, user, schema=None, max_tokens=400:
                        seen.append(user) or ('Bon choix.', 1.0))
    assistant.explain(BUILD)
    assert '€' not in seen[0] and '84/100' in seen[0] and '94/100' in seen[0]


def test_explanation_falls_back_when_the_llm_is_down(monkeypatch):
    fake_llm(monkeypatch, down=True)
    reply, source, _ = assistant.explain(BUILD)
    assert source == 'template' and 'BIOS' in reply


def test_no_feasible_build_is_explained_without_the_llm(monkeypatch):
    calls = fake_llm(monkeypatch, explanation='inventé')
    reply, source, _ = assistant.explain({**BUILD, 'status': 'no_feasible_build',
                                          'adjustments': ['Budget minimum : 379,92 €.']})
    assert source == 'template' and '379,92 €' in reply and calls == []


def test_the_llm_never_overrides_what_the_rules_read(monkeypatch):
    fake_llm(monkeypatch, extraction(budget_euros=1500, usage='office', min_ram_gb=64, cpu_brand='AMD'))
    constraints, suggestions, _ = assistant.extract('Une config pour streamer et faire de la 3D, 1 500 €, 64 Go de RAM')
    assert constraints['usage'] == 'creation'  # the keyword rule beats the LLM's misreading
    assert constraints['budget_euros'] == 1500 and constraints['min_ram_gb'] == 64
    assert constraints['cpu_brand'] is None and 'cpu_brand' not in suggestions  # never named: dropped


def test_suggestions_are_asked_not_applied(monkeypatch):
    fake_llm(monkeypatch, extraction(usage='gaming'))
    monkeypatch.setattr(assistant.builds, 'build', lambda body: pytest.fail('must not build without a budget'))
    result = assistant.chat(ChatRequest(message='Quel PC me conseillez-vous ?'))
    assert result['constraints']['usage'] is None and result['suggestions'] == {'usage': 'gaming'}
    assert 'vouliez-vous un usage jeu vidéo' in result['reply']


def test_a_named_brand_is_kept(monkeypatch):
    fake_llm(monkeypatch, extraction(budget_euros=900, cpu_brand='Intel'))
    constraints, _, _ = assistant.extract('Un PC à 900 € avec un Core i5')
    assert constraints['cpu_brand'] == 'Intel'


def test_circuit_breaker_skips_a_down_llm(monkeypatch):
    from ai_service.clients import llm as client
    calls = []

    def refused(*args, **kwargs):
        calls.append(1)
        raise client.httpx.ConnectError('refused')

    monkeypatch.setattr(client.httpx, 'post', refused)
    monkeypatch.setitem(client._STATE, 'down_until', 0.0)
    with pytest.raises(client.LlmUnavailable):
        client.chat('s', 'u')
    with pytest.raises(client.LlmUnavailable):
        client.chat('s', 'u')
    assert calls == [1]
    monkeypatch.setitem(client._STATE, 'down_until', 0.0)
