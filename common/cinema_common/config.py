"""Налаштування сервісу зі змінних оточення."""
import os
import socket

SERVICE_NAME = os.getenv("SERVICE_NAME", "unknown")
INSTANCE_ID = socket.gethostname()  # репліка, що обробила запит

DATABASE_URL = os.getenv("DATABASE_URL", "postgresql://postgres:postgres@localhost:5432/postgres")
RABBITMQ_URL = os.getenv("RABBITMQ_URL", "amqp://guest:guest@localhost:5672/")

# Keycloak: issuer - адреса для браузера, JWKS - з мережі Docker
OIDC_ISSUER = os.getenv("OIDC_ISSUER", "http://localhost:8080/realms/cinema")
OIDC_JWKS_URL = os.getenv("OIDC_JWKS_URL", f"{OIDC_ISSUER}/protocol/openid-connect/certs")
OIDC_AUDIENCE = os.getenv("OIDC_AUDIENCE", "cinema-api")

# Контракт OpenAPI сервісу (у образі - з contracts/openapi): його показують /openapi.json і Swagger UI
OPENAPI_CONTRACT = os.getenv("OPENAPI_CONTRACT", "")

CORS_ORIGINS = [o.strip() for o in os.getenv("CORS_ORIGINS", "").split(",") if o.strip()]
