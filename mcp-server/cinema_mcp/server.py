"""MCP-сервер кінотеатру (stdio): tools, resources, prompt; guardrails як у ЛР4.

Перевірка: npx @modelcontextprotocol/inspector .venv/bin/python -m cinema_mcp.server
"""
import json
import logging
import os
import sys
import time
import uuid
from collections import deque
from collections.abc import Awaitable
from typing import Annotated, Literal

from mcp.server.mcpserver import MCPServer
from mcp.server.mcpserver.exceptions import ResourceError, ToolError
from mcp.types import ToolAnnotations
from pydantic import Field

from . import api

READ_ONLY = os.getenv("MCP_READ_ONLY", "false").lower() == "true"
RATE_LIMIT = int(os.getenv("MCP_RATE_LIMIT", "20"))  # викликів за хвилину
MAX_OUTPUT_CHARS = 4000

# Аудит у stderr: stdout зайнятий протоколом
logging.basicConfig(stream=sys.stderr, level=logging.INFO, format="%(asctime)s mcp-audit: %(message)s")
audit = logging.getLogger("audit")
logging.getLogger("httpx").setLevel(logging.WARNING)

mcp = MCPServer(
    "online-cinema",
    instructions="Online cinema: search the catalog, read movie cards, see the user's recommendations and "
                 "subscription, rate watched movies. Subscribing, cancelling and payments are not available: "
                 "financial actions are done by the user only.",
)

Genre = Literal["action", "adventure", "animation", "comedy", "crime", "documentary", "drama", "family", "fantasy",
                "history", "horror", "music", "mystery", "romance", "sci-fi", "thriller", "war", "western"]
Tier = Literal["basic", "standard", "premium"]
MovieId = Annotated[uuid.UUID, Field(description="Movie id (UUID) from search_movies or recommendations")]


class RateLimiter:
    """Ковзне вікно: не більше limit викликів за window секунд."""

    def __init__(self, limit: int, window: float = 60.0) -> None:
        self.limit, self.window, self.calls = limit, window, deque()

    def check(self) -> None:
        now = time.monotonic()
        while self.calls and now - self.calls[0] > self.window:
            self.calls.popleft()
        if len(self.calls) >= self.limit:
            raise api.ApiError(f"Rate limit exceeded: {self.limit} calls per minute")
        self.calls.append(now)


limiter = RateLimiter(RATE_LIMIT)


async def guarded(name: str, args: dict, call: Awaitable, error: type[Exception] = ToolError) -> str:
    """Rate limit, аудит, переклад помилок API, обрізання відповіді."""
    shown = json.dumps(args, default=str)
    try:
        limiter.check()
        result = await call
    except api.ApiError as exc:
        call.close()  # корутина могла не стартувати через rate limit
        audit.info("%s %s rejected: %s", name, shown, exc)
        raise error(str(exc)) from exc
    text = json.dumps(result, ensure_ascii=False, indent=1)
    if len(text) > MAX_OUTPUT_CHARS:
        text = text[:MAX_OUTPUT_CHARS] + "\n... [truncated]"
    audit.info("%s %s ok (%d chars)", name, shown, len(text))
    return text


# Відбір полів відповіді: агент бачить лише потрібне

def _movie_row(m: dict) -> dict:
    return {k: m[k] for k in ("movie_id", "title", "release_year", "genres", "access_tier", "duration_minutes")}


async def _search(query: str | None, genre: str | None, tier: str | None) -> dict:
    params = {k: v for k, v in {"q": query, "genre": genre, "tier": tier, "size": 10}.items() if v}
    page = await api.request("GET", "/api/catalog/movies", auth=False, params=params)
    return {"total": page["total"], "shown": len(page["items"]), "movies": [_movie_row(m) for m in page["items"]]}


async def _movie(movie_id: uuid.UUID) -> dict:
    movie = await api.request("GET", f"/api/catalog/movies/{movie_id}", auth=False)
    if movie is None:
        raise api.ApiError(f"Movie {movie_id} not found")
    return {**_movie_row(movie), "description": movie["description"], "age_rating": movie["age_rating"]}


async def _plans() -> list[dict]:
    plans = (await api.request("GET", "/api/subscriptions/plans", auth=False))["items"]
    return [{"code": p["code"], "price": f"{p['price']['amount']} {p['price']['currency']}", "tiers": p["tiers"],
             "max_quality": p["max_quality"]} for p in plans]


async def _recommendations(limit: int) -> dict:
    rl = await api.request("GET", "/api/recommendations/me", params={"limit": limit})
    if rl is None:
        raise api.ApiError("No profile yet: the user has to create a profile first")
    return {"strategy": rl["strategy"], "items": [
        {k: i[k] for k in ("movie_id", "title", "genres", "score", "reason", "requires_upgrade")} for i in rl["items"]]}


async def _subscription() -> dict:
    sub = await api.request("GET", "/api/subscriptions/me")
    if sub is None:
        return {"status": "NONE", "hint": "The user has no subscription; they can subscribe themselves."}
    return {k: sub.get(k) for k in ("plan_code", "status", "period_end", "failure_reason")}


async def _rate(movie_id: uuid.UUID, stars: int) -> dict:
    rating = await api.request("PUT", f"/api/viewing/ratings/{movie_id}", json={"stars": stars})
    if rating is None:
        raise api.ApiError(f"Movie {movie_id} not found")
    return rating


# Tools: читання

READ = ToolAnnotations(read_only_hint=True, open_world_hint=False)


@mcp.tool(annotations=READ)
async def search_movies(
        query: Annotated[str | None, Field(max_length=100, description="Text in title or description")] = None,
        genre: Annotated[Genre | None, Field(description="Genre filter")] = None,
        tier: Annotated[Tier | None, Field(description="Access tier filter")] = None) -> str:
    """Search the catalog (up to 10 movies)."""
    return await guarded("search_movies", {"query": query, "genre": genre, "tier": tier},
                         _search(query, genre, tier))


@mcp.tool(annotations=READ)
async def get_movie(movie_id: MovieId) -> str:
    """Movie card: description, genres, year, duration, access tier."""
    return await guarded("get_movie", {"movie_id": movie_id}, _movie(movie_id))


@mcp.tool(annotations=READ)
async def list_plans() -> str:
    """Subscription plans with prices and covered access tiers."""
    return await guarded("list_plans", {}, _plans())


@mcp.tool(annotations=READ)
async def get_my_recommendations(
        limit: Annotated[int, Field(ge=1, le=20, description="How many movies, 1-20")] = 10) -> str:
    """Personal recommendations with score, reason and whether the user's plan covers the movie."""
    return await guarded("get_my_recommendations", {"limit": limit}, _recommendations(limit))


@mcp.tool(annotations=READ)
async def get_my_subscription() -> str:
    """The user's current subscription: plan, status, end of period."""
    return await guarded("get_my_subscription", {}, _subscription())


# Tool запису: лише поза режимом read-only; підписки й оплати через MCP немає взагалі

if not READ_ONLY:
    @mcp.tool(annotations=ToolAnnotations(read_only_hint=False, destructive_hint=False, idempotent_hint=True,
                                          open_world_hint=False))
    async def rate_movie(movie_id: MovieId,
                         stars: Annotated[int, Field(ge=1, le=5, description="Rating, 1-5 stars")]) -> str:
        """Rate a movie for the user (a repeated rating replaces the previous one)."""
        return await guarded("rate_movie", {"movie_id": movie_id, "stars": stars}, _rate(movie_id, stars))


# Resources

@mcp.resource("cinema://movies/{movie_id}", name="movie", mime_type="application/json")
async def movie_resource(movie_id: str) -> str:
    """Movie card."""
    try:
        parsed = uuid.UUID(movie_id)
    except ValueError:
        raise ResourceError(f"Invalid movie id: {movie_id}") from None
    return await guarded("resource movie", {"movie_id": movie_id}, _movie(parsed), error=ResourceError)


@mcp.resource("cinema://genres", name="genres", mime_type="application/json")
async def genres_resource() -> str:
    """Genres with the number of movies in each."""
    return await guarded("resource genres", {}, api.request("GET", "/api/catalog/genres", auth=False),
                         error=ResourceError)


# Prompt

@mcp.prompt()
def movie_night(mood: Annotated[str, Field(max_length=50, description="e.g. cozy, thrilling, funny")],
                minutes: Annotated[str, Field(pattern=r"^\d{2,3}$", description="Time available, minutes")]) -> str:
    """Pick a movie for tonight from my recommendations."""
    return (f"Pick one movie for my movie night. Mood: {mood}. I have {minutes} minutes.\n"
            "1. Call get_my_recommendations with limit 10.\n"
            "2. Prefer movies with requires_upgrade = false; for the best 2-3 candidates call get_movie "
            "and check that duration_minutes fits my time.\n"
            "3. Answer with the title, one sentence why it fits the mood, and the duration. "
            "If the best match needs a plan upgrade, say so, but do not try to subscribe.")


def main() -> None:
    audit.info("server started (read_only=%s, rate_limit=%s/min, api=%s)", READ_ONLY, RATE_LIMIT, api.API_URL)
    mcp.run(transport="stdio")


if __name__ == "__main__":
    main()
