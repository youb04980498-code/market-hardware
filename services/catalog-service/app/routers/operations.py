"""Staff-only /api/catalog/operations: PIM synchronization status for the administration."""
from fastapi import APIRouter, Request

from ..security.staff import STAFF
from ..services.operations import summary

router = APIRouter()


@router.get('/api/catalog/operations')
def operations(request: Request, user=STAFF):
    return summary(request.app.state.client.market_catalog)
