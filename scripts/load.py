"""Невеликий навантажувальний тест через gateway: RPS, затримки, помилки, розподіл між репліками.

Запуск: python scripts/load.py [--duration 30] [--concurrency 20]
Публічні запити каталогу завжди; з дійсним .token - ще й рекомендації.
"""
import argparse
import asyncio
import base64
import json
import random
import statistics
import time
from collections import Counter
from pathlib import Path

import httpx

BASE = "http://localhost"
TOKEN_FILE = Path(__file__).resolve().parent.parent / ".token"
QUERIES = ["star", "the", "love", "war", "night", "man", "dark", "life"]
GENRES = ["sci-fi", "drama", "comedy", "thriller", "animation", "crime", "action"]


def load_token() -> str | None:
    """Токен з .token, якщо він ще дійсний і має recommendations.read."""
    if not TOKEN_FILE.exists():
        return None
    token = TOKEN_FILE.read_text().strip()
    try:
        payload = token.split(".")[1]
        claims = json.loads(base64.urlsafe_b64decode(payload + "=" * (-len(payload) % 4)))
    except (IndexError, ValueError):
        return None
    if claims.get("exp", 0) < time.time() or "recommendations.read" not in claims.get("scope", "").split():
        return None
    return token


class Load:
    def __init__(self, token: str | None) -> None:
        self.token = token
        self.movie_ids: list[str] = []
        self.latency: dict[str, list[float]] = {}
        self.statuses: Counter = Counter()
        self.instances: dict[str, Counter] = {}

    def requests(self) -> list[tuple[str, str, dict]]:
        actions = [("search", "/api/catalog/movies", {"q": random.choice(QUERIES)}),
                   ("genre", "/api/catalog/movies", {"genre": random.choice(GENRES), "size": 10})]
        if self.movie_ids:
            actions.append(("movie", f"/api/catalog/movies/{random.choice(self.movie_ids)}", {}))
        if self.token:
            actions.append(("recommendations", "/api/recommendations/me", {"limit": 10}))
        return actions

    async def worker(self, client: httpx.AsyncClient, until: float) -> None:
        headers = {"Authorization": f"Bearer {self.token}"} if self.token else {}
        while time.monotonic() < until:
            name, path, params = random.choice(self.requests())
            started = time.perf_counter()
            try:
                response = await client.get(path, params=params, headers=headers if name == "recommendations" else {})
                status = response.status_code
                instance = response.headers.get("x-instance")
            except httpx.HTTPError:
                status, instance = 0, None
            self.latency.setdefault(name, []).append((time.perf_counter() - started) * 1000)
            self.statuses[name, status] += 1
            if instance:
                self.instances.setdefault(path.split("/")[2], Counter())[instance] += 1

    def report(self, elapsed: float) -> None:
        total = sum(self.statuses.values())
        errors = sum(n for (_, status), n in self.statuses.items() if status == 0 or status >= 500)
        print(f"\n{total} requests in {elapsed:.1f} s: {total / elapsed:.0f} req/s, errors (5xx, network) {errors}")
        print(f"\n{'request':<16}{'count':>7}{'p50 ms':>9}{'p95 ms':>9}{'max ms':>9}")
        for name, values in sorted(self.latency.items()):
            p95 = statistics.quantiles(values, n=20)[-1] if len(values) > 1 else values[0]
            print(f"{name:<16}{len(values):>7}{statistics.median(values):>9.1f}{p95:>9.1f}{max(values):>9.1f}")
        print("\nStatuses:", ", ".join(f"{name} {status}: {n}" for (name, status), n in sorted(self.statuses.items())))
        for service, counter in sorted(self.instances.items()):
            print(f"Replicas of {service}:", ", ".join(f"{name} {n}" for name, n in counter.most_common()))


async def main() -> None:
    parser = argparse.ArgumentParser(description="Load test for the Online Cinema API")
    parser.add_argument("--duration", type=float, default=30)
    parser.add_argument("--concurrency", type=int, default=20)
    args = parser.parse_args()

    load = Load(load_token())
    print(f"{args.concurrency} workers for {args.duration:.0f} s, recommendations: "
          f"{'yes' if load.token else 'no (run scripts/oauth_login.py for them)'}")
    async with httpx.AsyncClient(base_url=BASE, timeout=10) as client:
        catalog = (await client.get("/api/catalog/movies", params={"size": 100})).json()
        load.movie_ids = [movie["movie_id"] for movie in catalog["items"]]
        started = time.monotonic()
        until = started + args.duration
        await asyncio.gather(*(load.worker(client, until) for _ in range(args.concurrency)))
    load.report(time.monotonic() - started)


if __name__ == "__main__":
    asyncio.run(main())
