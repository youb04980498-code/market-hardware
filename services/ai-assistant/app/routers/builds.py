"""Public /api/ai endpoints: the PC Build Solver (step 22a) and the conversational assistant (step 22b)."""
from fastapi import APIRouter

from market_common.common import fail, remote

from ..core.config import SERVICE
from ..repositories import graph
from ..schemas.build import BuildRequest, BuildResponse, ChatRequest, ChatResponse
from ..security.dependencies import USER
from ..services import assistant, builds

router = APIRouter()


@router.post('/api/ai/builds', response_model=BuildResponse)
def create_build(body: BuildRequest, user=USER):
    """A complete, compatible PC within budget from one warehouse, with its evidence; or no_feasible_build."""
    return builds.build(body)


@router.post('/api/ai/chat', response_model=ChatResponse)
def chat(body: ChatRequest, user=USER):
    """Natural-language request: the LLM extracts the constraints and explains; the solver chooses the parts."""
    return assistant.chat(body)


@router.get('/health')
@router.get('/api/ai/health')
def health():
    remote(SERVICE, 'auth', 'GET', '/health')
    try:
        graph.ping()
    except graph.GraphUnavailable:
        fail(503, 'GRAPH_UNAVAILABLE', 'Compatibility graph unavailable')
    return {'status': 'ok', 'service': SERVICE}
