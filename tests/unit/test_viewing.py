"""Перегляди: право доступу за планом, сеанс, оцінка."""
import uuid
from datetime import UTC, datetime, timedelta

import pytest
from viewing_service.domain.viewing import AccessDenied, Entitlement, Rating, ViewingSession
from viewing_service.generated.models import SessionStatus

FUTURE = datetime.now(UTC) + timedelta(days=30)


@pytest.mark.parametrize("plan, movie, allowed", [
    ("basic", "basic", True), ("basic", "standard", False), ("standard", "standard", True),
    ("standard", "premium", False), ("premium", "premium", True), ("premium", "basic", True),
])
def test_rank_of_plan_covers_movie_tier(plan, movie, allowed):
    entitlement = Entitlement(plan, True, FUTURE)
    if allowed:
        Entitlement.check(entitlement, movie)
    else:
        with pytest.raises(AccessDenied) as exc:
            Entitlement.check(entitlement, movie)
        assert exc.value.code == "plan_upgrade_required"


@pytest.mark.parametrize("entitlement", [
    None,
    Entitlement("premium", False, FUTURE),  # скасована
    Entitlement("premium", True, datetime.now(UTC) - timedelta(seconds=1)),  # період минув
])
def test_no_active_subscription(entitlement):
    with pytest.raises(AccessDenied) as exc:
        Entitlement.check(entitlement, "basic")
    assert exc.value.code == "subscription_required"


def test_session_requires_entitlement():
    with pytest.raises(AccessDenied):
        ViewingSession.start(uuid.uuid4(), uuid.uuid4(), None, "basic")


def test_session_completes_once_at_90_percent():
    s = ViewingSession.start(uuid.uuid4(), uuid.uuid4(), Entitlement("basic", True, FUTURE), "basic")
    assert s.report_progress(50) is False and s.status == SessionStatus.IN_PROGRESS
    assert s.report_progress(90) is True and s.status == SessionStatus.COMPLETED  # movie.watched
    assert s.report_progress(100) is False  # повторно не публікується


@pytest.mark.parametrize("stars", [0, 6])
def test_rating_range(stars):
    with pytest.raises(ValueError):
        Rating.give(uuid.uuid4(), uuid.uuid4(), stars)
