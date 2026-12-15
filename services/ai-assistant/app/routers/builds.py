"""Public /api/ai endpoints: the PC Build Solver (step 22a) and the conversational assistant (step 22b)."""
from fastapi import APIRouter

from market_common.common import fail, remote

from ..core.config import SERVICE
from ..repositories import graph
from ..schemas.build import (
    BuildRequest,
    BuildResponse,
    ChatRequest,
    ChatResponse,
    CompatibilityAnswer,
    CompatibilityQuestion,
    ProofReplay,
    ProofVerdict,
)
from ..security.dependencies import USER
from ..services import assistant, builds, compatibility

router = APIRouter()


@router.post('/api/ai/builds', response_model=BuildResponse)
def create_build(body: BuildRequest, user=USER):
    """A complete, compatible PC within budget from one warehouse, with its evidence; or no_feasible_build."""
    return builds.build(body)


@router.post('/api/ai/chat', response_model=ChatResponse)
def chat(body: ChatRequest, user=USER):
    """Natural-language request: the LLM extracts the constraints and explains; the solver chooses the parts."""
    return assistant.chat(body)


@router.post('/api/ai/compatibility', response_model=CompatibilityAnswer)
def compatibility_question(body: CompatibilityQuestion, user=USER):
    """Step 25: is product A compatible with product B? Answered from Neo4j rows only, with the Cypher proof."""
    return compatibility.check(body.product_a, body.product_b)


@router.post('/api/ai/proofs/verify', response_model=ProofVerdict)
def verify_proof(body: ProofReplay, user=USER):
    """Step 25: replays a proof (only the proof query, read-only) and says whether Neo4j still returns the same rows."""
    return compatibility.verify(body.cypher, body.parameters, body.expected_rows)


@router.get('/health')
@router.get('/api/ai/health')
def health():
    remote(SERVICE, 'auth', 'GET', '/health')
    try:
        graph.ping()
    except graph.GraphUnavailable:
        fail(503, 'GRAPH_UNAVAILABLE', 'Compatibility graph unavailable')
    return {'status': 'ok', 'service': SERVICE}
