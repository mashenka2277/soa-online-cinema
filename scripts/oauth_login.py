"""Вхід через Keycloak (Authorization Code + PKCE), access token зберігається в .token.

Запуск: python scripts/oauth_login.py [cinema-web|cinema-admin|cinema-agent]
"""
import base64
import hashlib
import http.server
import json
import secrets
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
import webbrowser
from datetime import UTC, datetime
from pathlib import Path

KEYCLOAK = "http://localhost:8080/realms/cinema/protocol/openid-connect"
REDIRECT_URI = "http://localhost:8765/callback"
TOKEN_FILE = Path(__file__).resolve().parent.parent / ".token"

# Scopes, які клієнт може отримати (realm-cinema.json)
CLIENT_SCOPES = {
    "cinema-web": "profile.read profile.write subscription.read subscription.write billing.read "
                  "viewing.read viewing.write recommendations.read notifications.read",
    "cinema-admin": "catalog.write",
    "cinema-agent": "profile.read subscription.read viewing.read viewing.write recommendations.read",
}


def pkce_pair() -> tuple[str, str]:
    """code_verifier і code_challenge (S256)."""
    verifier = secrets.token_urlsafe(64)
    challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).rstrip(b"=").decode()
    return verifier, challenge


def wait_for_code(state: str, timeout: float = 600) -> str:  # реєстрація з листом триває кілька хвилин
    """Локальний redirect URI: приймає code і перевіряє state."""
    result: dict = {}

    class Callback(http.server.BaseHTTPRequestHandler):
        def do_GET(self):
            url = urllib.parse.urlparse(self.path)
            if url.path != "/callback":
                self.send_response(404)
                self.end_headers()
                return
            result.update(urllib.parse.parse_qsl(url.query))
            ok = "code" in result and result.get("state") == state
            self.send_response(200 if ok else 400)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.end_headers()
            text = "Login completed. You can close this tab." if ok else "Login failed. See the terminal."
            self.wfile.write(f"<h3>{text}</h3>".encode())

        def log_message(self, *args):
            pass

    server = http.server.HTTPServer(("localhost", 8765), Callback)
    server.timeout = 1
    deadline = time.monotonic() + timeout
    while not result and time.monotonic() < deadline:
        server.handle_request()
    server.server_close()

    if not result:
        sys.exit("Login timed out")
    if "error" in result:
        sys.exit(f"Authorization error: {result['error']}: {result.get('error_description', '')}")
    if result.get("state") != state:
        sys.exit("State mismatch: possible CSRF, login aborted")
    return result["code"]


def exchange_code(client_id: str, code: str, verifier: str) -> dict:
    """Обмін code + code_verifier на токени."""
    form = urllib.parse.urlencode({"grant_type": "authorization_code", "code": code, "redirect_uri": REDIRECT_URI,
                                   "client_id": client_id, "code_verifier": verifier}).encode()
    try:
        with urllib.request.urlopen(f"{KEYCLOAK}/token", data=form, timeout=10) as response:
            return json.load(response)
    except urllib.error.HTTPError as exc:
        sys.exit(f"Token request failed: {exc.code} {exc.read().decode()}")


def claims_of(token: str) -> dict:
    """Payload JWT лише для показу (підпис перевіряють сервіси)."""
    payload = token.split(".")[1]
    return json.loads(base64.urlsafe_b64decode(payload + "=" * (-len(payload) % 4)))


def main() -> None:
    client_id = sys.argv[1] if len(sys.argv) > 1 else "cinema-web"
    if client_id not in CLIENT_SCOPES:
        sys.exit(f"Usage: python scripts/oauth_login.py [{'|'.join(CLIENT_SCOPES)}]")

    verifier, challenge = pkce_pair()
    state = secrets.token_urlsafe(16)
    scope = f"openid {CLIENT_SCOPES[client_id]}"
    auth_url = f"{KEYCLOAK}/auth?" + urllib.parse.urlencode({
        "response_type": "code", "client_id": client_id, "redirect_uri": REDIRECT_URI,
        "scope": scope, "state": state, "code_challenge": challenge, "code_challenge_method": "S256",
    })
    print(f"1. Authorization request: client {client_id}, PKCE S256")
    print(f"   scope: {scope}")
    print("   Opening the browser: sign in, register or use GitHub...")
    webbrowser.open(auth_url)

    code = wait_for_code(state)
    print(f"2. Authorization code received: {code[:8]}... (state verified)")

    tokens = exchange_code(client_id, code, verifier)
    print(f"3. Tokens received, access token expires in {tokens['expires_in']} s")

    claims = claims_of(tokens["access_token"])
    shown = {k: claims.get(k) for k in ("iss", "aud", "azp", "sub", "email", "preferred_username", "scope")}
    shown["exp"] = datetime.fromtimestamp(claims["exp"], UTC).isoformat(timespec="seconds")
    print("4. Access token claims:")
    print(json.dumps(shown, indent=2, ensure_ascii=False))

    TOKEN_FILE.write_text(tokens["access_token"])
    print(f"5. Saved to {TOKEN_FILE.name}. Example:")
    print('   curl -s http://localhost/api/profiles/me -H "Authorization: Bearer $(cat .token)"')


if __name__ == "__main__":
    main()
