"""REST-клієнт до кінотеатру через gateway від імені користувача (токен з .token)."""
import os
from pathlib import Path

import httpx

API_URL = os.getenv("API_URL", "http://localhost")
TOKEN_FILE = Path(os.getenv("MCP_TOKEN_FILE", Path(__file__).resolve().parents[2] / ".token"))
LOGIN_HINT = "run: python scripts/oauth_login.py cinema-agent"


class ApiError(Exception):
    """Відмова API з поясненням для агента."""


def _token() -> str:
    # Читається щоразу: після повторного входу перезапуск сервера не потрібен
    try:
        return TOKEN_FILE.read_text().strip()
    except FileNotFoundError:
        raise ApiError(f"Not signed in: {LOGIN_HINT}") from None


async def request(method: str, path: str, *, auth: bool = True, **kwargs) -> dict | None:
    headers = {"Authorization": f"Bearer {_token()}"} if auth else {}
    try:
        async with httpx.AsyncClient(base_url=API_URL, timeout=10) as client:
            response = await client.request(method, path, headers=headers, **kwargs)
    except httpx.HTTPError as exc:
        raise ApiError(f"Cinema API unavailable ({type(exc).__name__})") from exc
    if response.status_code == 401:
        raise ApiError(f"Token missing or expired: {LOGIN_HINT}")
    if response.status_code == 404:
        return None
    if response.status_code >= 400:
        problem = response.json() if "json" in response.headers.get("content-type", "") else {}
        raise ApiError(f"{problem.get('title')}: {problem.get('detail', problem.get('code', ''))}")
    return response.json()
