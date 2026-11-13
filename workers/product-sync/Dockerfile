FROM python:3.12.13-slim@sha256:229a2c5bfa27522db7815ea81f9bed70af17ccb9de9fc7ad142b1877b5830d36
WORKDIR /app
COPY services/catalog-service/requirements.txt /app/requirements.txt
COPY services/catalog-service/requirements.lock /app/requirements.lock
RUN pip install --no-cache-dir -r /app/requirements.txt -c /app/requirements.lock
COPY libs/market-common /app/libs/market-common
COPY workers/product-sync /app/workers/product-sync
COPY services/catalog-service /app/services/catalog-service
RUN ln -s app /app/services/catalog-service/catalog_service
COPY data/schemas/mongodb /app/data/schemas/mongodb
COPY data/catalog /app/data/catalog
COPY data/pim /app/data/pim
COPY data/neo4j /app/data/neo4j
ENV PYTHONPATH=/app:/app/libs/market-common:/app/libs/market-analytics:/app/services/catalog-service:/app/services/analytics-service:/app/data/pipelines/lakehouse:/app/services/auth-service:/app/services/orders-service:/app/services/stock-service:/app/services/payment-service:/app/workers/product-sync:/app/workers/outbox-publisher:/app/workers/checkout-saga:/app/workers/log-retention
RUN useradd --uid 10002 --create-home market
USER market
CMD ["python", "-m", "product_sync.main"]
