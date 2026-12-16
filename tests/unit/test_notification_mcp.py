"""Сповіщення (повтори, шаблони) і guardrails MCP-сервера."""
import uuid

import pytest
from cinema_mcp import api, server
from notification_service.domain import templates
from notification_service.domain.notification import MAX_ATTEMPTS, InvalidTransition, Notification
from notification_service.generated.models import NotificationStatus, Template


def notification() -> Notification:
    return Notification.create(uuid.uuid4(), "a@example.com", Template.WELCOME, "Hi", "Body", None)


def test_notification_sent():
    n = notification()
    n.mark_sent()
    assert n.status == NotificationStatus.SENT and n.sent_at and n.attempts == 1
    with pytest.raises(InvalidTransition):
        n.mark_sent()


def test_notification_fails_after_max_attempts():
    n = notification()
    for _ in range(MAX_ATTEMPTS - 1):
        n.mark_attempt_failed()
        assert n.status == NotificationStatus.PENDING and n.next_attempt_at > n.created_at
    n.mark_attempt_failed()
    assert n.status == NotificationStatus.FAILED and n.attempts == MAX_ATTEMPTS


@pytest.mark.parametrize("template", list(Template))
def test_every_template_renders(template):
    subject, body = templates.render(template, name="Ann", plan="basic", period_end="1 May 2027",
                                     failure=templates.FAILURE_TEXT["timeout"],
                                     advice=templates.RETRY_ADVICE["timeout"], amount="149.00 UAH")
    assert subject and "Hi Ann," in body and body.endswith("- Online Cinema team")


def test_failure_texts_cover_all_saga_reasons():
    from cinema_common.generated.events import SubscriptionFailureReason
    assert set(templates.FAILURE_TEXT) == set(templates.RETRY_ADVICE) == {str(r) for r in SubscriptionFailureReason}


def test_timeout_advice_is_retry_later_not_another_card():
    _, body = templates.render(Template.SUBSCRIPTION_PAYMENT_FAILED, name="Ann", plan="basic",
                               failure=templates.FAILURE_TEXT["timeout"], advice=templates.RETRY_ADVICE["timeout"])
    assert "try again in a few minutes" in body and "another card" not in body


# MCP guardrails

def test_rate_limiter():
    limiter = server.RateLimiter(2)
    limiter.check()
    limiter.check()
    with pytest.raises(api.ApiError):
        limiter.check()


async def test_guarded_truncates_long_output():
    async def big():
        return {"text": "x" * 10_000}
    out = await server.guarded("test", {}, big())
    assert len(out) <= server.MAX_OUTPUT_CHARS + 20 and out.endswith("[truncated]")


async def test_guarded_turns_api_error_into_tool_error():
    async def denied():
        raise api.ApiError("Forbidden: plan_upgrade_required")
    with pytest.raises(server.ToolError):
        await server.guarded("test", {}, denied())


async def test_no_financial_tools():
    tools = {t.name for t in await server.mcp.list_tools()}
    assert not any(word in name for name in tools for word in ("subscribe", "cancel", "pay", "charge", "refund"))
