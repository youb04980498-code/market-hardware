FROM python:3.12.13-slim@sha256:229a2c5bfa27522db7815ea81f9bed70af17ccb9de9fc7ad142b1877b5830d36
WORKDIR /app
COPY services/recommendation-service/requirements* /app/
RUN pip install --no-cache-dir -r requirements.txt -c requirements.lock
COPY libs/market-common /app/libs/market-common
COPY services/recommendation-service /app/services/recommendation-service
ENV PYTHONPATH=/app/libs/market-common:/app/services/recommendation-service
RUN useradd --uid 10003 --create-home market
USER market
CMD ["uvicorn", "recommendation_service.main:app", "--host", "0.0.0.0", "--port", "8080", "--no-access-log"]
