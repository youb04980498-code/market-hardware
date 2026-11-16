FROM python:3.12.13-slim@sha256:229a2c5bfa27522db7815ea81f9bed70af17ccb9de9fc7ad142b1877b5830d36
WORKDIR /app
# Same pinned dependencies as the analytics service (confluent-kafka, httpx).
COPY services/analytics-service/requirements.txt /app/requirements.txt
COPY services/analytics-service/requirements.lock /app/requirements.lock
RUN pip install --no-cache-dir -r /app/requirements.txt -c /app/requirements.lock
COPY workers/click-generator /app/workers/click-generator
ENV PYTHONPATH=/app/workers/click-generator PYTHONUNBUFFERED=1
RUN useradd --uid 10002 --create-home market
USER market
CMD ["python", "-m", "click_generator.main"]
