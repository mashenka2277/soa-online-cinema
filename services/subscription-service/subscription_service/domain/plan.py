"""Тарифні плани: ціна, ранг і доступні рівні фільмів."""
from dataclasses import dataclass
from decimal import Decimal

from ..generated.models import AccessTier, PlanCode, VideoQuality


@dataclass(frozen=True)
class Plan:
    code: PlanCode
    name: str
    rank: int  # basic < standard < premium
    price: Decimal
    max_quality: VideoQuality

    @property
    def tiers(self) -> list[AccessTier]:
        """Рівні фільмів, не вищі за ранг плану."""
        return [AccessTier(p.code) for p in PLANS.values() if p.rank <= self.rank]

    @property
    def tier(self) -> AccessTier:
        """Найвищий доступний рівень."""
        return AccessTier(self.code)


CURRENCY = "UAH"
PLANS = {p.code: p for p in (
    Plan(PlanCode.BASIC, "Basic", 1, Decimal("149.00"), VideoQuality.HD),
    Plan(PlanCode.STANDARD, "Standard", 2, Decimal("249.00"), VideoQuality.FULL_HD),
    Plan(PlanCode.PREMIUM, "Premium", 3, Decimal("349.00"), VideoQuality.UHD_4_K),
)}
