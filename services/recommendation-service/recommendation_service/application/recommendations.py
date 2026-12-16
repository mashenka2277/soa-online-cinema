"""Сценарії рекомендацій: перерахунок (подієвий з дебаунсом або примусовий) і читання готового списку."""
import logging
import uuid

import asyncpg
from cinema_common import db
from cinema_common.errors import NotFound

from ..domain.recommendation import RecommendationList
from ..infrastructure import llm, repository

BATCH = 20

log = logging.getLogger("recommendations")


async def _compute(conn: asyncpg.Connection, user_id: uuid.UUID) -> RecommendationList | None:
    taste = await repository.taste(conn, user_id)
    if taste is None:
        return None
    return RecommendationList.build(taste, await repository.movies(conn), await repository.popularity(conn),
                                    await repository.plan_tier(conn, user_id))


async def _rebuild(user_id: uuid.UUID) -> RecommendationList | None:
    """Обчислити, за потреби переписати пояснення LLM (поза транзакцією) і зберегти."""
    async with db.pool.acquire() as conn:
        rl = await _compute(conn, user_id)
    if rl is None:
        return None
    reasons = await llm.explain(rl.items)
    if reasons:
        rl = rl.with_reasons(reasons)
    async with db.pool.acquire() as conn:
        await repository.save_list(conn, rl)
    top = rl.items[0] if rl.items else None
    log.info("recommendations for %s: %s, %d items, top %s (%.3f)", user_id, rl.strategy, len(rl.items),
             top.title if top else "-", top.score if top else 0)
    return rl


async def recompute_due() -> None:
    """Фонова задача: перерахунок для користувачів, чий дебаунс минув."""
    async with db.transaction() as conn:
        users = await repository.take_due(conn, BATCH)
    for user_id in users:
        await _rebuild(user_id)


def _profile_not_found(user_id: uuid.UUID) -> NotFound:
    return NotFound("profile_not_found", f"No taste profile for user {user_id}: create a profile first")


def _top(rl: RecommendationList, limit: int) -> RecommendationList:
    return RecommendationList(rl.user_id, rl.strategy, rl.generated_at, rl.items[:limit])


async def get(user_id: uuid.UUID, limit: int) -> RecommendationList:
    """Готовий список; якщо його ще немає - обчислити зараз."""
    async with db.pool.acquire() as conn:
        rl = await repository.load_list(conn, user_id)
    rl = rl or await _rebuild(user_id)
    if rl is None:
        raise _profile_not_found(user_id)
    return _top(rl, limit)


async def refresh(user_id: uuid.UUID, limit: int) -> RecommendationList:
    rl = await _rebuild(user_id)
    if rl is None:
        raise _profile_not_found(user_id)
    return _top(rl, limit)
