FROM python:3.12.13-slim@sha256:229a2c5bfa27522db7815ea81f9bed70af17ccb9de9fc7ad142b1877b5830d36
WORKDIR /app
COPY services/payment-service/requirements.txt /app/requirements.txt
COPY services/payment-service/requirements.lock /app/requirements.lock
COPY workers/invoice/requirements.txt /app/invoice-requirements.txt
COPY workers/invoice/requirements.lock /app/invoice-requirements.lock
RUN pip install --no-cache-dir -r /app/requirements.txt -c /app/requirements.lock \
 && pip install --no-cache-dir -r /app/invoice-requirements.txt -c /app/invoice-requirements.lock
COPY libs/market-common /app/libs/market-common
COPY workers/invoice /app/workers/invoice
COPY services/payment-service /app/services/payment-service
RUN ln -s app /app/services/payment-service/payment_service
ENV PYTHONPATH=/app:/app/libs/market-common:/app/services/payment-service:/app/workers/invoice
RUN useradd --uid 10002 --create-home market
USER market
CMD ["python", "-m", "invoice_worker.main"]
