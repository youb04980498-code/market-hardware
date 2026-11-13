FROM eclipse-temurin:17-jre-jammy@sha256:b3054a20e1a851574cdb1692dd0db5310c647e62214a2a7abecbec1b9e3ae8f1 AS java
FROM python:3.12.13-slim@sha256:229a2c5bfa27522db7815ea81f9bed70af17ccb9de9fc7ad142b1877b5830d36
WORKDIR /app
COPY --from=java /opt/java/openjdk /opt/java/openjdk
ENV JAVA_HOME=/opt/java/openjdk PATH=/opt/java/openjdk/bin:$PATH PYTHONUNBUFFERED=1 SPARK_LOCAL_IP=127.0.0.1 PYSPARK_PYTHON=python
COPY data/pipelines/lakehouse/requirements.txt /app/requirements.txt
COPY data/pipelines/lakehouse/requirements.lock /app/requirements.lock
RUN pip install --no-cache-dir -r /app/requirements.txt -c /app/requirements.lock
COPY data/pipelines/lakehouse/download_jars.py data/pipelines/lakehouse/jars.lock.json /app/jars-setup/
RUN python /app/jars-setup/download_jars.py /app/jars /app/jars-setup/jars.lock.json && java -version
COPY libs/market-common /app/libs/market-common
COPY libs/market-analytics /app/libs/market-analytics
COPY contracts/events /app/contracts/events
COPY services/analytics-service /app/services/analytics-service
COPY data/pipelines/lakehouse /app/data/pipelines/lakehouse
ENV PYTHONPATH=/app:/app/libs/market-common:/app/libs/market-analytics:/app/services/catalog-service:/app/services/analytics-service:/app/data/pipelines/lakehouse:/app/services/auth-service:/app/services/orders-service:/app/services/stock-service:/app/services/payment-service:/app/workers/product-sync:/app/workers/outbox-publisher:/app/workers/checkout-saga:/app/workers/log-retention
RUN useradd --uid 10002 --create-home market
USER market
CMD ["python", "-m", "market_lakehouse.main"]
