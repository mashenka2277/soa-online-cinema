"""Клієнт OHS каталогу: початкове заповнення read model фільмів через gateway."""
import os
from collections.abc import AsyncIterator

import httpx

GATEWAY_URL = os.getenv("GATEWAY_URL", "http://gateway")


async def all_movies() -> AsyncIterator[dict]:
    """Усі фільми каталогу посторінково."""
    async with httpx.AsyncClient(base_url=GATEWAY_URL, timeout=5) as client:
        page = 1
        while True:
            response = await client.get("/api/catalog/movies", params={"page": page, "size": 100})
            response.raise_for_status()
            data = response.json()
            for movie in data["items"]:
                yield movie
            if page * data["size"] >= data["total"]:
                return
            page += 1
