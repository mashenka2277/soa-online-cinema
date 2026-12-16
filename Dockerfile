# Образ мікросервісу: cinema-common + пакет одного сервісу (ARG SERVICE)
FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 PIP_NO_CACHE_DIR=1 PIP_DISABLE_PIP_VERSION_CHECK=1
WORKDIR /app

# Спільний шар для всіх сервісів: cinema-common і сторонні пакети точних версій
COPY constraints.txt .
COPY common ./common
RUN pip install -c constraints.txt ./common

# Код лише цього сервісу: чужих контекстів в образі немає
ARG SERVICE
COPY services/${SERVICE}-service ./service
RUN pip install -c constraints.txt ./service

# Контракт сервісу: /openapi.json і Swagger UI показують саме його
COPY contracts/openapi/${SERVICE}.yaml ./contract.yaml
ENV OPENAPI_CONTRACT=/app/contract.yaml

RUN useradd --create-home appuser
USER appuser

ENV SERVICE_NAME=${SERVICE}-service APP_MODULE=${SERVICE}_service.main:app
EXPOSE 8000
CMD ["sh", "-c", "exec uvicorn $APP_MODULE --host 0.0.0.0 --port 8000"]
