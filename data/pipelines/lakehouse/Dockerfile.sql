# Step 12d (ADR 0021): on-demand interactive SQL engine over the lakehouse. DuckDB, no JVM.
# The delta and httpfs extensions are fetched at build time: the running engine needs no internet.
FROM python:3.12.13-slim@sha256:229a2c5bfa27522db7815ea81f9bed70af17ccb9de9fc7ad142b1877b5830d36
WORKDIR /app
ENV PYTHONUNBUFFERED=1 PYTHONPATH=/app/data/pipelines/lakehouse
COPY data/pipelines/lakehouse/requirements-sql.txt /app/requirements-sql.txt
RUN pip install --no-cache-dir -r /app/requirements-sql.txt
RUN useradd --uid 10003 --create-home market
USER market
RUN python -c "import duckdb; c = duckdb.connect(); c.execute('INSTALL httpfs'); c.execute('INSTALL delta'); c.execute('LOAD httpfs'); c.execute('LOAD delta')"
COPY data/pipelines/lakehouse/market_lakehouse/__init__.py data/pipelines/lakehouse/market_lakehouse/sql.py /app/data/pipelines/lakehouse/market_lakehouse/
ENTRYPOINT ["python", "-m", "market_lakehouse.sql"]