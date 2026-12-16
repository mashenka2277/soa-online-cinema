"""ACL до LLM (Gemini, OpenAI-сумісний API): пояснення топ-3 з guardrails; при збої лишаються шаблонні."""
import json
import logging
import os

import httpx

from ..domain.recommendation import Recommendation

ENABLED = os.getenv("LLM_EXPLANATIONS", "false").lower() == "true"
API_KEY = os.getenv("GEMINI_API_KEY", "")
MODEL = os.getenv("GEMINI_MODEL", "gemini-3.5-flash-lite")
BASE_URL = "https://generativelanguage.googleapis.com/v1beta/openai"

TOP = 3
MAX_TOKENS = 400
TIMEOUT = 10
TOKEN_BUDGET = 20000  # на процес; після вичерпання лише шаблонні пояснення
MAX_CHARS = 160

SYSTEM = ("You explain movie recommendations to a viewer. For each movie write one friendly English sentence "
          "based only on the given facts. Reply with a JSON array of strings in the same order, nothing else.")

log = logging.getLogger("llm")
_used = 0


async def explain(items: list[Recommendation]) -> list[str] | None:
    """Нові пояснення для перших TOP позицій або None."""
    global _used
    items = items[:TOP]
    if not (ENABLED and API_KEY and items) or _used >= TOKEN_BUDGET:
        return None
    facts = [{"title": i.title, "genres": i.genres, "reason": i.reason} for i in items]
    try:
        async with httpx.AsyncClient(timeout=TIMEOUT) as client:
            response = await client.post(
                f"{BASE_URL}/chat/completions", headers={"Authorization": f"Bearer {API_KEY}"},
                json={"model": MODEL, "max_tokens": MAX_TOKENS, "reasoning_effort": "low",
                      "messages": [{"role": "system", "content": SYSTEM},
                                   {"role": "user", "content": json.dumps(facts)}]})
            response.raise_for_status()
        body = response.json()
        _used += body.get("usage", {}).get("total_tokens", 0)
        text = body["choices"][0]["message"]["content"].strip().removeprefix("```json").strip("`\n ")
        reasons = json.loads(text)
        if not (isinstance(reasons, list) and len(reasons) == len(items) and all(
                isinstance(r, str) and r.strip() for r in reasons)):
            raise ValueError("unexpected answer format")
    except (httpx.HTTPError, KeyError, ValueError) as exc:
        log.warning("LLM explanations unavailable, keeping template reasons: %r", exc)
        return None
    log.info("LLM explanations for %d items, tokens used %d / %d", len(items), _used, TOKEN_BUDGET)
    return [" ".join(r.split())[:MAX_CHARS] for r in reasons]
