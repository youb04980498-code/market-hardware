# Step 18 (ADR 0025): reverse ETL -- lakehouse (DuckDB, read-only account) -> UnoPim, on demand.
# The PIM client is product-sync's, so the written revisions are exactly what product-sync approves.
FROM python:3.12.13-slim@sha256:229a2c5bfa27522db7815ea81f9bed70af17ccb9de9fc7ad142b1877b5830d36
WORKDIR /app
ENV PYTHONUNBUFFERED=1
COPY services/catalog-service/requirements.txt /app/requirements.txt
COPY services/catalog-service/requirements.lock /app/requirements.lock
COPY data/pipelines/lakehouse/requirements-sql.txt /app/requirements-sql.txt
RUN pip install --no-cache-dir -r /app/requirements.txt -c /app/requirements.lock \
    && pip install --no-cache-dir -r /app/requirements-sql.txt
COPY libs/market-common /app/libs/market-common
COPY workers/product-sync /app/workers/product-sync
COPY services/catalog-service /app/services/catalog-service
RUN ln -s app /app/services/catalog-service/catalog_service
COPY data/schemas/mongodb /app/data/schemas/mongodb
COPY data/pipelines/lakehouse/market_lakehouse/__init__.py data/pipelines/lakehouse/market_lakehouse/sql.py /app/data/pipelines/lakehouse/market_lakehouse/
COPY workers/reverse-etl /app/workers/reverse-etl
ENV PYTHONPATH=/app:/app/libs/market-common:/app/services/catalog-service:/app/workers/product-sync:/app/workers/reverse-etl:/app/data/pipelines/lakehouse
RUN useradd --uid 10004 --create-home market
USER market
RUN python -c "import duckdb; c = duckdb.connect(); c.execute('INSTALL httpfs'); c.execute('INSTALL delta')"
ENTRYPOINT ["python", "-m", "reverse_etl.main"]
