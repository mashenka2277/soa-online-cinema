"""recommendation-service: точка входу."""
from cinema_common.app import create_app, periodic
from cinema_common.messaging import broker

from .api.routes import router
from .application import projections, recommendations
from .infrastructure.repository import SCHEMA


async def subscribe() -> None:
    await broker.subscribe("recommendation.q", {
        "profile.created": projections.on_profile,
        "profile.updated": projections.on_profile,
        "movie.published": projections.on_movie,
        "movie.updated": projections.on_movie,
        "movie.watched": projections.on_watched,
        "movie.rated": projections.on_rated,
        "subscription.activated": projections.on_subscription_activated,
        "subscription.cancelled": projections.on_subscription_cancelled,
    })


app = create_app(title="Recommendation Service", api_prefix="/api/recommendations", routers=[router],
                 schema_sql=SCHEMA, on_startup=subscribe,
                 background=[projections.sync_catalog, periodic(recommendations.recompute_due, 1)])
