"""viewing-service: точка входу."""
from cinema_common.app import create_app
from cinema_common.messaging import broker

from .api.routes import router
from .application import projections
from .infrastructure.repository import SCHEMA


async def subscribe() -> None:
    # Read models каталогу й прав доступу
    await broker.subscribe("viewing.q", {"movie.published": projections.on_movie,
                                         "movie.updated": projections.on_movie,
                                         "subscription.activated": projections.on_subscription_activated,
                                         "subscription.cancelled": projections.on_subscription_cancelled})


app = create_app(title="Viewing Service", api_prefix="/api/viewing", routers=[router], schema_sql=SCHEMA,
                 on_startup=subscribe, background=[projections.sync_catalog])
