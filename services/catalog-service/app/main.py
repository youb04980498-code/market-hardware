"""Catalog service entry point: `uvicorn catalog_service.main:app` (Compose service `catalog-graphql`)."""
from contextlib import asynccontextmanager

from fastapi import FastAPI, HTTPException

from market_common.telemetry import instrument

from .core import cache
from .core.config import SERVICE, mongo
from .repositories import graph
from .repositories.products import Catalogue
from .routers import graphql, operations


@asynccontextmanager
async def lifespan(application):
    application.state.client = mongo('read')
    application.state.catalogue = Catalogue(application.state.client)
    yield
    application.state.client.close()


app = FastAPI(title='Market Hardware Catalogue', lifespan=lifespan)
app.include_router(operations.router)


async def context():
    return {'catalogue': app.state.catalogue}


# Response cache first, instrumentation around it: cache hits are still counted and traced (step 6b).
cache.middleware(app)
instrument(app, SERVICE)
app.include_router(graphql.router(context), prefix='/graphql')


@app.get('/health')
def health():
    try:
        app.state.client.admin.command('ping')
        graph.query('RETURN 1 AS ready')
        return {'status': 'ok'}
    except Exception:  # noqa: BLE001 -- readiness boundary
        raise HTTPException(status_code=503, detail='Catalogue dependencies unavailable') from None
