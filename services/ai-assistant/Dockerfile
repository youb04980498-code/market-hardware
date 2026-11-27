FROM python:3.12.13-slim@sha256:229a2c5bfa27522db7815ea81f9bed70af17ccb9de9fc7ad142b1877b5830d36
WORKDIR /app
COPY services/ai-assistant/requirements.txt /app/requirements.txt
COPY services/ai-assistant/requirements.lock /app/requirements.lock
RUN pip install --no-cache-dir -r /app/requirements.txt -c /app/requirements.lock
COPY libs/market-common /app/libs/market-common
COPY services/ai-assistant /app/services/ai-assistant
RUN ln -s app /app/services/ai-assistant/ai_service
ENV PYTHONPATH=/app:/app/libs/market-common:/app/services/ai-assistant
RUN useradd --uid 10002 --create-home market
USER market
CMD ["uvicorn", "ai_service.main:app", "--host", "0.0.0.0", "--port", "8080"]
