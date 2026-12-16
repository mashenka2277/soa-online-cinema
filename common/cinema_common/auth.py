"""Перевірка JWT від Keycloak і OAuth scopes (resource server)."""
import asyncio
import logging
from dataclasses import dataclass
from typing import Annotated

import jwt
from fastapi import Depends
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer

from . import config
from .errors import Forbidden, ServiceUnavailable, Unauthorized

log = logging.getLogger("auth")
_jwks = jwt.PyJWKClient(config.OIDC_JWKS_URL, cache_keys=True, lifespan=300, timeout=5)
_bearer = HTTPBearer(auto_error=False)


@dataclass(frozen=True)
class Principal:
    """Власник токена: користувач або service account."""
    user_id: str  # sub
    email: str | None
    client_id: str | None  # azp
    scopes: frozenset[str]


def _challenge(error: str | None = None, description: str | None = None, scope: str | None = None) -> dict:
    """Заголовок WWW-Authenticate (RFC 6750)."""
    params = ['realm="cinema"']
    if error:
        params.append(f'error="{error}"')
    if description:
        params.append(f'error_description="{description.replace(chr(34), chr(39))}"')
    if scope:
        params.append(f'scope="{scope}"')
    return {"WWW-Authenticate": "Bearer " + ", ".join(params)}


def _decode(token: str) -> dict:
    key = _jwks.get_signing_key_from_jwt(token)
    return jwt.decode(token, key.key, algorithms=["RS256"], audience=config.OIDC_AUDIENCE, issuer=config.OIDC_ISSUER,
                      options={"require": ["exp", "iat", "iss", "aud", "sub"]})


async def verify_token(token: str) -> dict:
    try:
        return await asyncio.to_thread(_decode, token)  # JWKS запитується без блокування циклу подій
    except jwt.PyJWKClientConnectionError as exc:
        log.warning("JWKS unavailable: %s", exc)
        raise ServiceUnavailable("auth_unavailable", "Authorization server unavailable") from exc
    except jwt.PyJWTError as exc:
        detail = f"Invalid token: {exc}"
        raise Unauthorized("invalid_token", detail, _challenge("invalid_token", detail)) from exc


def require_scopes(*scopes: str):
    """Залежність FastAPI: валідний JWT з усіма scopes."""

    async def dependency(credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(_bearer)]) -> Principal:
        if credentials is None:
            raise Unauthorized("token_required", "Bearer token required", _challenge())
        claims = await verify_token(credentials.credentials)
        granted = frozenset(claims.get("scope", "").split())
        missing = [s for s in scopes if s not in granted]
        if missing:
            log.info("denied %s: missing scopes %s", claims.get("azp"), missing)
            required = " ".join(scopes)
            detail = f"Insufficient scope: requires {required}"
            raise Forbidden("insufficient_scope", detail, _challenge("insufficient_scope", detail, required))
        return Principal(user_id=claims["sub"], email=claims.get("email"), client_id=claims.get("azp"),
                         scopes=granted)

    return dependency
