"""Шаблони листів: тема й текст (англійською)."""
from ..generated.models import Template

FAILURE_TEXT = {
    "card_declined": "your card was declined",
    "insufficient_funds": "there were not enough funds on your card",
    "provider_error": "the payment provider could not process the payment",
    "timeout": "the payment provider did not respond in time; if you were charged, the money will be refunded",
}
RETRY_ADVICE = {  # проблема в картці - інша картка; на боці провайдера - повтор пізніше
    "card_declined": "Please try again with another card.",
    "insufficient_funds": "Please top up your card or try again with another card.",
    "provider_error": "Please try again in a few minutes.",
    "timeout": "Please try again in a few minutes.",
}

_TEMPLATES = {
    Template.WELCOME: (
        "Welcome to Online Cinema, {name}!",
        ("Hi {name},\n\nyour Online Cinema profile is ready. We have already picked movies for you based on "
        "your favourite genres - open your recommendations to start watching.\n\nChoose a plan to unlock "
        "the catalog: basic 149 UAH, standard 249 UAH or premium 349 UAH per month.")),
    Template.SUBSCRIPTION_ACTIVATED: (
        "Your {plan} subscription is active",
        "Hi {name},\n\nyour {plan} subscription is active until {period_end}. Enjoy watching!"),
    Template.SUBSCRIPTION_PAYMENT_FAILED: (
        "Payment for your {plan} subscription failed",
        ("Hi {name},\n\nwe could not activate your {plan} subscription: {failure}.\n\n"
        "{advice}")),
    Template.SUBSCRIPTION_CANCELLED: (
        "Your {plan} subscription is cancelled",
        "Hi {name},\n\nyour {plan} subscription has been cancelled. We hope to see you again soon."),
    Template.PAYMENT_REFUNDED: (
        "Refund of {amount}",
        ("Hi {name},\n\nwe have refunded {amount} to your card. It may take a few days to appear "
        "on your statement.")),
}


def render(template: Template, **context: str) -> tuple[str, str]:
    subject, body = _TEMPLATES[template]
    signature = "\n\n- Online Cinema team"
    return subject.format(**context), body.format(**context) + signature
