"""Step 25: compatibility answers come only from the rows of the Cypher proof (fake graph, no infrastructure)."""
import pytest
from fastapi import HTTPException

from ai_service.repositories import graph
from ai_service.services import compatibility, solver

CPU = solver.Part(1001, 'CPU', 'Ryzen 5 7600', 'AMD', 'MH-CPU-1001', 18_900, 3, {})
BOARD = solver.Part(1007, 'MOTHERBOARD', 'B650M PRO', 'MSI', 'MH-MB-1007', 13_900, 5, {})
GPU = solver.Part(1019, 'GPU', 'Radeon RX 7600', 'AMD', 'MH-GPU-1019', 27_900, 2, {})
ROW = {'rule': 'socket_and_memory_type_match', 'rule_version': 'rules-v3-1', 'provenance': 'synthetic_rule_engine_v1',
       'validated_at': '2026-11-01', 'from_version': 3, 'to_version': 5}


@pytest.fixture
def graph_rows(monkeypatch):
    calls, rows = [], []
    monkeypatch.setattr(compatibility.catalog, 'published_parts', lambda: ([CPU, BOARD, GPU], None))

    def prove(rule, from_id, to_id):
        calls.append((rule, from_id, to_id))
        return {'cypher': graph.PROOF, 'parameters': {'rule': rule, 'from_id': from_id, 'to_id': to_id},
                'access_mode': 'READ', 'rows': list(rows), 'executed_at': '2026-12-15T16:00:00+00:00', 'seconds': 0.01}

    monkeypatch.setattr(compatibility.graph, 'prove', prove)
    return calls, rows


def test_compatible_only_when_neo4j_returns_the_edge(graph_rows):
    calls, rows = graph_rows
    rows.append(ROW)
    answer = compatibility.check(1007, 1001)  # either order: the edge is read in its stored direction
    assert calls == [('CPU_MOTHERBOARD_COMPATIBLE', 1001, 1007)]
    assert answer['status'] == 'VALIDATED' and 'socket_and_memory_type_match' in answer['answer']
    assert answer['proof']['cypher'] == graph.PROOF and answer['proof']['access_mode'] == 'READ'


def test_no_row_means_not_proven_never_compatible(graph_rows):
    answer = compatibility.check(1001, 1007)
    assert answer['status'] == 'NOT_PROVEN' and '0 ligne' in answer['answer'] and 'compatibles' not in answer['answer']


def test_an_edge_for_another_publication_version_does_not_count(graph_rows):
    _, rows = graph_rows
    rows.append({**ROW, 'to_version': 4})
    assert compatibility.check(1001, 1007)['status'] == 'NOT_PROVEN'


def test_unknown_product_and_pairs_without_a_rule(graph_rows):
    calls, _ = graph_rows
    assert compatibility.check(1001, 999999)['status'] == 'UNKNOWN_PRODUCT'
    assert compatibility.check(1001, 1019)['status'] == 'NO_DIRECT_RULE'
    assert calls == []  # nothing to prove: the graph is not even asked


@pytest.mark.parametrize('cypher', ['MATCH (n) DETACH DELETE n', 'MATCH (n) RETURN n',
                                    graph.PROOF + ' UNION MATCH (n) RETURN n'])
def test_replay_refuses_any_query_but_the_proof(graph_rows, cypher):
    with pytest.raises(HTTPException) as refused:
        compatibility.verify(cypher, {'rule': 'CPU_MOTHERBOARD_COMPATIBLE', 'from_id': 1001, 'to_id': 1007}, [])
    assert refused.value.detail['code'] == 'PROOF_QUERY_NOT_ALLOWED'


@pytest.mark.parametrize('parameters', [{'rule': 'CPU_MOTHERBOARD_COMPATIBLE', 'from_id': 1001},
                                        {'rule': 'ANYTHING', 'from_id': 1001, 'to_id': 1007},
                                        {'rule': 'CPU_MOTHERBOARD_COMPATIBLE', 'from_id': '1001', 'to_id': 1007},
                                        {'rule': 'CPU_MOTHERBOARD_COMPATIBLE', 'from_id': 1001, 'to_id': 1007, 'x': 1}])
def test_replay_refuses_unexpected_parameters(graph_rows, parameters):
    with pytest.raises(HTTPException) as refused:
        compatibility.verify(graph.PROOF, parameters, [])
    assert refused.value.detail['code'] == 'PROOF_PARAMETERS_INVALID'


def test_replay_compares_the_rows(graph_rows):
    _, rows = graph_rows
    rows.append(ROW)
    parameters = {'rule': 'CPU_MOTHERBOARD_COMPATIBLE', 'from_id': 1001, 'to_id': 1007}
    assert compatibility.verify(graph.PROOF, parameters, [ROW])['matches'] is True
    assert compatibility.verify(graph.PROOF, parameters, [])['matches'] is False


@pytest.mark.parametrize(('message', 'pair'), [
    ('Est-ce que le 1001 est compatible avec le 1010 ?', (1001, 1010)),
    ('le #1019 rentre dans le #1035 ?', (1019, 1035)),
    ('MH-CPU-1001 va avec MH-MB-1007 ?', (1001, 1007)),
    ('PC gamer à 1200 €', None),
    ('compatible avec 1001 ?', None),
])
def test_compatibility_questions_are_recognised(message, pair):
    assert compatibility.asked_pair(message) == pair
