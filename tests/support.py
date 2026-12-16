"""Допоміжне для contract і e2e: адреси стеку, Keycloak CLI, psql, очікування, Mailpit."""
import os
import subprocess
import time
from dataclasses import dataclass
from pathlib import Path

import httpx

REPO = Path(__file__).resolve().parents[1]
GATEWAY = os.getenv("GATEWAY_URL", "http://localhost")
TOKEN_URL = "http://localhost:8080/realms/cinema/protocol/openid-connect/token"
MAILPIT = "http://localhost:8025/api/v1"
VIEWER_SCOPES = ("openid profile.read profile.write subscription.read subscription.write billing.read viewing.read "
                 "viewing.write recommendations.read notifications.read")
DATABASES = {  # дані тестового користувача в кожному контексті
    "profile_db": ["profiles"],
    "subscription_db": ["sagas WHERE subscription_id IN (SELECT subscription_id FROM subscriptions WHERE {u})",
                        "subscriptions"],
    "billing_db": ["payments"],
    "viewing_db": ["sessions", "ratings", "entitlements"],
    "recommendation_db": ["taste_profiles", "ratings", "views", "recommendation_lists", "pending_recomputes",
                          "entitlements"],
    "notification_db": ["notifications", "recipients"],
}


def kcadm(command: str) -> str:
    """Адмін-CLI Keycloak у контейнері (облікові дані адміна - з його оточення)."""
    login = ('/opt/keycloak/bin/kcadm.sh config credentials --server http://localhost:8080 --realm master '
             '--user "$KC_BOOTSTRAP_ADMIN_USERNAME" --password "$KC_BOOTSTRAP_ADMIN_PASSWORD" >/dev/null && ')
    return subprocess.run(["docker", "compose", "exec", "-T", "keycloak", "bash", "-c",
                           login + "/opt/keycloak/bin/kcadm.sh " + command],
                          cwd=REPO, capture_output=True, text=True, check=True).stdout


def psql(database: str, sql: str) -> str:
    return subprocess.run(["docker", "compose", "exec", "-T", "postgres", "psql", "-U", "postgres", "-d", database,
                           "-qAtc", sql], cwd=REPO, capture_output=True, text=True, check=True).stdout.strip()


def wait_for(probe, timeout: float = 15, interval: float = 0.5):
    """Повтор probe(), поки не поверне істинне значення (асинхронні процеси)."""
    deadline = time.monotonic() + timeout
    while True:
        result = probe()
        if result or time.monotonic() > deadline:
            return result
        time.sleep(interval)


@dataclass
class User:
    user_id: str
    email: str
    token: str

    @property
    def auth(self) -> dict:
        return {"Authorization": f"Bearer {self.token}"}


def mails(email: str) -> list[dict]:
    """Листи на адресу в Mailpit (новіші першими)."""
    response = httpx.get(f"{MAILPIT}/search", params={"query": f"to:{email}", "limit": 50})
    return response.json()["messages"] if response.status_code == 200 else []
