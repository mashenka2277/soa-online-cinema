"""notification-service: точка входу."""
from cinema_common.app import create_app, periodic
from cinema_common.messaging import broker

from .api.routes import router
from .application import notifications
from .infrastructure.repository import SCHEMA


async def subscribe() -> None:
    await broker.subscribe("notification.q", {
        "profile.created": notifications.on_profile_created,
        "profile.updated": notifications.on_profile_updated,
        "subscription.activated": notifications.on_subscription_activated,
        "subscription.payment_failed": notifications.on_subscription_payment_failed,
        "subscription.cancelled": notifications.on_subscription_cancelled,
        "payment.refunded": notifications.on_payment_refunded,
    })


app = create_app(title="Notification Service", api_prefix="/api/notifications", routers=[router],
                 schema_sql=SCHEMA, on_startup=subscribe, background=[periodic(notifications.deliver, 1)])
