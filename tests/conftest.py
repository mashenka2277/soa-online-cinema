"""Фікстури для contract і e2e: запущений стек, тимчасові користувачі Keycloak, прибирання даних."""
import json
import secrets
import uuid

import httpx
import pytest
from support import DATABASES, GATEWAY, MAILPIT, REPO, TOKEN_URL, VIEWER_SCOPES, User, kcadm, psql


@pytest.fixture(scope="session")
def api():
    try:
        httpx.get(f"{GATEWAY}/api/catalog/genres", timeout=3).raise_for_status()
    except httpx.HTTPError:
        pytest.skip("stack is not running: docker compose up -d")
    with httpx.Client(base_url=GATEWAY, timeout=15) as client:
        yield client


@pytest.fixture(scope="session")
def password_grant(api):
    """Password grant для cinema-web і cinema-agent лише на час тестів (у realm вимкнено)."""
    ids = {c: json.loads(kcadm(f"get clients -r cinema -q clientId={c} --fields id"))[0]["id"]
           for c in ("cinema-web", "cinema-agent")}
    for client_id in ids.values():
        kcadm(f"update clients/{client_id} -r cinema -s directAccessGrantsEnabled=true")
    try:
        yield
    finally:
        for client_id in ids.values():
            kcadm(f"update clients/{client_id} -r cinema -s directAccessGrantsEnabled=false")


@pytest.fixture
def make_user(password_grant):
    """Фабрика тимчасових глядачів; після тесту - видалення з Keycloak, баз і Mailpit."""
    created: list[User] = []

    def create(client: str = "cinema-web", scope: str = VIEWER_SCOPES) -> User:
        username, password = f"test-{uuid.uuid4().hex[:10]}", secrets.token_urlsafe(16)
        email = f"{username}@example.com"
        kcadm(f"create users -r cinema -s username={username} -s email={email} -s emailVerified=true "
              f"-s enabled=true -s firstName=Test -s lastName=User")
        kcadm(f"set-password -r cinema --username {username} --new-password '{password}'")
        user_id = json.loads(kcadm(f"get users -r cinema -q username={username} --fields id"))[0]["id"]
        token = httpx.post(TOKEN_URL, data={"grant_type": "password", "client_id": client, "username": username,
                                            "password": password, "scope": scope}).json()["access_token"]
        created.append(User(user_id, email, token))
        return created[-1]

    yield create
    for user in created:
        kcadm(f"delete users/{user.user_id} -r cinema")
        u = f"user_id = '{user.user_id}'"
        for database, tables in DATABASES.items():
            psql(database, "; ".join(f"DELETE FROM {t.format(u=u)}" + ("" if "WHERE" in t else f" WHERE {u}")
                                     for t in tables))
        httpx.delete(f"{MAILPIT}/search", params={"query": f"to:{user.email}"})


@pytest.fixture(scope="session")
def n8n_token(api):
    """Токен service account cinema-n8n (client credentials; секрет з .env, не виводиться)."""
    secret = next(line.split("=", 1)[1].strip() for line in (REPO / ".env").read_text().splitlines()
                  if line.startswith("N8N_CLIENT_SECRET="))
    return httpx.post(TOKEN_URL, data={"grant_type": "client_credentials", "client_id": "cinema-n8n",
                                       "client_secret": secret}).json()["access_token"]
