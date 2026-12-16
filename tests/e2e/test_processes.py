"""Наскрізні сценарії П1-П3 через gateway: справжні сервіси, брокер, Keycloak і Mailpit."""
import uuid

from support import mails, wait_for

NS = uuid.UUID("6f1c2b9e-3d4a-4f8e-9b7c-1a2d3e4f5a6b")  # ідентифікатори фільмів сіду
STAR_WARS = str(uuid.uuid5(NS, "Star Wars:1977"))  # basic
ALIEN = str(uuid.uuid5(NS, "Alien:1979"))  # basic
DUNE = str(uuid.uuid5(NS, "Dune: Part Two:2024"))  # premium


def onboard(api, user, genres=("sci-fi", "drama")):
    response = api.post("/api/profiles/me", headers=user.auth,
                        json={"display_name": "Test User", "favorite_genres": list(genres)})
    assert response.status_code == 201, response.text
    return response.json()


def subscribe(api, user, plan, card, statuses, timeout=15):
    response = api.post("/api/subscriptions", headers=user.auth, json={"plan_code": plan, "card_token": card})
    assert response.status_code == 202, response.text
    url = f"/api/subscriptions/{response.json()['subscription_id']}"

    def settled():
        body = api.get(url, headers=user.auth).json()
        return body if body["status"] in statuses else None

    subscription = wait_for(settled, timeout)
    assert subscription, f"subscription did not reach {statuses}"
    return subscription


def has_mail(user, subject, timeout=15):
    """Лист з темою прийшов у Mailpit (порядок листів від різних відправників не гарантований)."""
    return wait_for(lambda: subject in [m["Subject"] for m in mails(user.email)], timeout)


def recommendations(api, user, predicate, timeout=15):
    def ready():
        response = api.get("/api/recommendations/me", headers=user.auth)
        return response.json() if response.status_code == 200 and predicate(response.json()) else None

    return wait_for(ready, timeout)


def test_p1_registration_onboarding(api, make_user):
    """П1: користувач Keycloak -> профіль -> profile.created -> вітальний лист і стартові рекомендації."""
    user = make_user()
    profile = onboard(api, user)
    assert profile["user_id"] == user.user_id and profile["email"] == user.email
    assert api.get("/api/profiles/me", headers=user.auth).json() == profile

    again = api.post("/api/profiles/me", headers=user.auth, json={"display_name": "Again"})
    assert again.status_code == 409 and again.headers["content-type"] == "application/problem+json"

    assert has_mail(user, "Welcome to Online Cinema, Test User!")
    cold = recommendations(api, user, lambda b: b["strategy"] == "cold_start" and b["items"])
    assert cold, "no cold start recommendations"
    assert all(item["requires_upgrade"] for item in cold["items"])  # підписки ще немає


def test_p2_card_declined(api, make_user):
    """П2: відмова картки -> PAYMENT_FAILED, SAGA COMPENSATED, лист з причиною, без доступу до перегляду."""
    user = make_user()
    onboard(api, user)
    subscription = subscribe(api, user, "standard", "tok_declined", {"PAYMENT_FAILED"})
    assert subscription["failure_reason"] == "card_declined"
    assert subscription["saga"]["status"] == "COMPENSATED"

    payments = api.get("/api/billing/payments/me", headers=user.auth).json()["items"]
    assert [(p["status"], p["failure_reason"]) for p in payments] == [("FAILED", "card_declined")]
    assert has_mail(user, "Payment for your standard subscription failed")  # notification-service
    assert has_mail(user, "Still want to watch? Try another card")  # n8n, та сама подія з іншої черги

    watch = api.post("/api/viewing/sessions", headers=user.auth, json={"movie_id": STAR_WARS})
    assert watch.status_code == 403 and watch.json()["code"] == "subscription_required"


def test_p2_activation_and_cancel(api, make_user):
    """П2: успішна оплата -> ACTIVE -> права доступу за планом; скасування їх забирає."""
    user = make_user()
    onboard(api, user)
    subscription = subscribe(api, user, "basic", "tok_visa_ok", {"ACTIVE"})
    assert subscription["saga"]["status"] == "COMPLETED" and subscription["period_end"]
    assert has_mail(user, "Your basic subscription is active")

    second = api.post("/api/subscriptions", headers=user.auth, json={"plan_code": "premium",
                                                                     "card_token": "tok_visa_ok"})
    assert second.status_code == 409

    session = wait_for(lambda: (r := api.post("/api/viewing/sessions", headers=user.auth,
                                              json={"movie_id": STAR_WARS})).status_code == 201 and r)
    assert session and session.json()["playback_url"]
    premium = api.post("/api/viewing/sessions", headers=user.auth, json={"movie_id": DUNE})
    assert premium.status_code == 403 and premium.json()["code"] == "plan_upgrade_required"

    assert api.post("/api/subscriptions/me/cancel", headers=user.auth).json()["status"] == "CANCELLED"
    denied = wait_for(lambda: api.post("/api/viewing/sessions", headers=user.auth,
                                       json={"movie_id": STAR_WARS}).status_code == 403)
    assert denied, "access remains after cancel"


def test_p2_timeout_compensation(api, make_user):
    """П2: провайдер не відповів -> таймаут SAGA -> billing.refund -> пізнє списання повернуто (~45 с)."""
    user = make_user()
    onboard(api, user)
    subscription = subscribe(api, user, "basic", "tok_timeout", {"PAYMENT_FAILED"}, timeout=30)
    assert subscription["failure_reason"] == "timeout"

    def refunded():
        items = api.get("/api/billing/payments/me", headers=user.auth).json()["items"]
        return items if items and items[0]["status"] == "REFUNDED" else None

    assert wait_for(refunded, timeout=40), "late charge was not refunded"
    url = f"/api/subscriptions/{subscription['subscription_id']}"
    assert wait_for(lambda: api.get(url, headers=user.auth).json()["saga"]["step"] == "DONE")
    assert api.get(url, headers=user.auth).json()["saga"]["status"] == "COMPENSATED"
    assert has_mail(user, "Refund of 149.00 UAH", timeout=10)


def test_p3_personalized_recommendations(api, make_user):
    """П3: перегляд і оцінка -> movie.watched/movie.rated -> персональний список з поясненням."""
    user = make_user()
    onboard(api, user, genres=("sci-fi",))
    subscribe(api, user, "standard", "tok_visa_ok", {"ACTIVE"})

    session = wait_for(lambda: (r := api.post("/api/viewing/sessions", headers=user.auth,
                                              json={"movie_id": ALIEN})).status_code == 201 and r.json())
    finished = api.patch(f"/api/viewing/sessions/{session['session_id']}", headers=user.auth, json={"progress": 100})
    assert finished.json()["status"] == "COMPLETED"
    assert api.put(f"/api/viewing/ratings/{STAR_WARS}", headers=user.auth, json={"stars": 5}).status_code == 200

    history = api.get("/api/viewing/history/me", headers=user.auth).json()["items"]
    assert {item["movie_id"] for item in history} == {ALIEN, STAR_WARS}

    reco = recommendations(api, user, lambda b: b["strategy"] == "personalized"
                           and any(i["reason"] == "Because you rated Star Wars 5★" for i in b["items"]))
    assert reco, "recommendations were not personalized"
    ids = [item["movie_id"] for item in reco["items"]]
    assert ALIEN not in ids and STAR_WARS not in ids  # переглянуте й оцінене не рекомендуємо
    top = [item["genres"][0] for item in reco["items"][:10]]
    assert max(top.count(genre) for genre in top) <= 3  # різноманітність
    tiers = {item["movie_id"]: item["requires_upgrade"] for item in reco["items"]}
    assert tiers.get(DUNE, True)  # premium поза планом standard
