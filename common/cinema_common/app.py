"""Каркас мікросервісу: життєвий цикл, middleware, Problem Details, /health."""
import asyncio
import contextlib
import logging
import time
import uuid
from collections.abc import Awaitable, Callable, Sequence
from contextlib import asynccontextmanager
from pathlib import Path
from urllib.parse import quote

import yaml
from fastapi import APIRouter, FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.openapi.utils import get_openapi
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException

from . import config, db, logs, messaging, outbox
from .errors import AppError
from .logs import correlation_id
from .messaging import broker

Job = Callable[[], Awaitable[None]]
PROBLEM_TYPE = "https://cinema.example/problems/"

log = logging.getLogger("app")


def periodic(job: Job, interval: float) -> Job:
    """Фонова задача з інтервалом."""
    async def loop() -> None:
        while True:
            try:
                await job()
            except Exception:
                log.exception("%s failed", job.__name__)
            await asyncio.sleep(interval)

    loop.__name__ = job.__name__
    return loop


def problem(request: Request, status: int, title: str, detail: str | None = None, code: str | None = None,
            errors: list[dict] | None = None, headers: dict[str, str] | None = None) -> JSONResponse:
    """Відповідь RFC 9457."""
    body = {"type": PROBLEM_TYPE + code.replace("_", "-") if code else "about:blank",
            "title": title, "status": status, "instance": quote(request.url.path)}  # uri-reference
    if detail:
        body["detail"] = detail
    if code:
        body["code"] = code
    if errors:
        body["errors"] = errors
    return JSONResponse(body, status_code=status, headers=headers, media_type="application/problem+json")


def create_app(*, title: str, api_prefix: str, routers: Sequence[APIRouter] = (), schema_sql: str = "",
               on_startup: Job | None = None, background: Sequence[Job] = ()) -> FastAPI:
    logs.setup()
    http_log = logging.getLogger("http")

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        await db.connect(schema_sql + outbox.SCHEMA + messaging.SCHEMA)
        await broker.connect()
        if on_startup:
            await on_startup()  # підписки на черги, сід
        tasks = [asyncio.create_task(job()) for job in (outbox.relay, *background)]
        yield
        for task in tasks:
            task.cancel()
        with contextlib.suppress(asyncio.CancelledError):
            await asyncio.gather(*tasks)
        await broker.close()
        await db.pool.close()

    # Swagger UI доступний через gateway під префіксом сервісу; вхід - через Keycloak (PKCE)
    app = FastAPI(title=title, lifespan=lifespan, docs_url=f"{api_prefix}/docs",
                  openapi_url=f"{api_prefix}/openapi.json", redoc_url=None,
                  swagger_ui_oauth2_redirect_url=f"{api_prefix}/docs/oauth2-redirect",
                  swagger_ui_init_oauth={"clientId": "cinema-web",
                                         "usePkceWithAuthorizationCodeGrant": True})

    # Contract-first: документація = контракт (PSM); схема, згенерована з роутів, - для перевірки відповідності
    if config.OPENAPI_CONTRACT:
        contract = yaml.safe_load(Path(config.OPENAPI_CONTRACT).read_text())
        app.openapi = lambda: contract

    @app.get(f"{api_prefix}/openapi.runtime.json", include_in_schema=False)
    async def runtime_openapi():  # до роутерів: інакше його перехопить /{id}
        return get_openapi(title=app.title, version=app.version, routes=app.routes)

    for router in routers:
        app.include_router(router)

    @app.middleware("http")
    async def context(request: Request, call_next):
        token = correlation_id.set(request.headers.get("X-Correlation-ID") or str(uuid.uuid4()))
        start = time.perf_counter()
        try:
            response = await call_next(request)
            response.headers["X-Instance"] = f"{config.SERVICE_NAME}@{config.INSTANCE_ID}"
            response.headers["X-Correlation-ID"] = correlation_id.get()
            if request.url.path != "/health":
                http_log.info("%s %s %d", request.method, request.url.path, response.status_code,
                              extra={"duration_ms": round((time.perf_counter() - start) * 1000, 1)})
            return response
        finally:
            correlation_id.reset(token)

    app.add_middleware(
        CORSMiddleware,
        allow_origins=config.CORS_ORIGINS,
        allow_methods=["GET", "POST", "PUT", "PATCH", "OPTIONS"],
        allow_headers=["Authorization", "Content-Type", "X-Correlation-ID"],
        expose_headers=["Location", "X-Instance", "X-Correlation-ID"],
    )

    @app.exception_handler(AppError)
    async def app_error(request: Request, exc: AppError):
        return problem(request, exc.status, exc.title, exc.detail, exc.code, headers=exc.headers)

    @app.exception_handler(RequestValidationError)
    async def validation_error(request: Request, exc: RequestValidationError):
        errors = [{"field": ".".join(str(p) for p in e["loc"][1:]) or e["loc"][0], "message": e["msg"]}
                  for e in exc.errors()]
        return problem(request, 422, "Unprocessable Content", "Request validation failed", "validation_error",
                       errors=errors)

    @app.exception_handler(HTTPException)
    async def http_error(request: Request, exc: HTTPException):
        if exc.status_code == 400:  # FastAPI: тіло не розібрано як JSON
            return problem(request, 422, "Unprocessable Content", str(exc.detail), "invalid_json")
        return problem(request, exc.status_code, str(exc.detail), headers=exc.headers)

    @app.exception_handler(Exception)
    async def unexpected_error(request: Request, exc: Exception):
        log.exception("unhandled error")
        return problem(request, 500, "Internal Server Error")

    @app.get("/health", include_in_schema=False)
    async def health():
        ok = db.pool is not None
        return JSONResponse({"status": "UP" if ok else "DOWN", "instance": config.INSTANCE_ID},
                            status_code=200 if ok else 503)

    return app
