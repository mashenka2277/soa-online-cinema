"""REST API сповіщень за contracts/openapi/notification.yaml."""
import uuid
from typing import Annotated

from cinema_common.auth import Principal, require_scopes
from fastapi import APIRouter, Depends

from ..application import notifications
from ..generated.models import Notification, NotificationList

router = APIRouter(prefix="/api/notifications")
Reader = Annotated[Principal, Depends(require_scopes("notifications.read"))]


@router.get("/me", tags=["notifications"], operation_id="listMyNotifications",
            summary="Emails sent to the authenticated user, newest first")
async def list_my_notifications(owner: Reader) -> NotificationList:
    items = await notifications.of_user(uuid.UUID(owner.user_id))
    return NotificationList(items=[Notification(
        notification_id=n.notification_id, channel=n.channel, recipient=n.recipient, template=n.template,
        subject=n.subject, status=n.status, created_at=n.created_at, sent_at=n.sent_at) for n in items])
