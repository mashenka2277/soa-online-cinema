# Образ mock провайдера: окрема зовнішня система, без cinema-common
FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 PIP_NO_CACHE_DIR=1 PIP_DISABLE_PIP_VERSION_CHECK=1
WORKDIR /app

COPY constraints.txt .
COPY payment-provider ./payment-provider
RUN pip install -c constraints.txt ./payment-provider

RUN useradd --create-home appuser
USER appuser

EXPOSE 8000
CMD ["uvicorn", "payment_provider.main:app", "--host", "0.0.0.0", "--port", "8000"]
