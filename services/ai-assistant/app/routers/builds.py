"""Public /api/ai endpoints (step 22a: the PC Build Solver; the conversational assistant comes in 22b)."""
from fastapi import APIRouter

from market_common.common import fail, remote

from ..core.config import SERVICE
from ..repositories import graph
from ..schemas.build import BuildRequest, BuildResponse
from ..security.dependencies import USER
from ..services import builds

router = APIRouter()


@router.post('/api/ai/builds', response_model=BuildResponse)
def create_build(body: BuildRequest, user=USER):
    """A complete, compatible PC within budget from one warehouse, with its evidence; or no_feasible_build."""
    return builds.build(body)


@router.get('/health')
@router.get('/api/ai/health')
def health():
    remote(SERVICE, 'auth', 'GET', '/health')
    try:
        graph.ping()
    except graph.GraphUnavailable:
        fail(503, 'GRAPH_UNAVAILABLE', 'Compatibility graph unavailable')
    return {'status': 'ok', 'service': SERVICE}
