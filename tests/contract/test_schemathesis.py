"""Property-based перевірка контрактів Schemathesis на запущеному стеку (через gateway)."""
import subprocess
import sys
from pathlib import Path

import pytest
from support import GATEWAY, REPO

SERVICES = ["profile", "catalog", "subscription", "billing", "viewing", "recommendation", "notification"]
SCHEMATHESIS = Path(sys.executable).with_name("schemathesis")


def schemathesis(service: str, *options: str) -> None:
    result = subprocess.run([str(SCHEMATHESIS), "run", f"contracts/openapi/{service}.yaml", "--url", GATEWAY,
                             "-n", "20", "--seed", "1", *options], cwd=REPO, capture_output=True, text=True, check=False)
    assert result.returncode == 0, result.stdout[-3000:]


@pytest.mark.parametrize("service", SERVICES)
def test_anonymous(api, service):
    """Без токена: 401 у форматі контракту, валідація параметрів, жодних 5xx."""
    schemathesis(service)


@pytest.mark.parametrize("service", SERVICES)
def test_viewer_reads(api, make_user, service):
    """З токеном глядача: усі GET-операції відповідають схемам контракту."""
    viewer = make_user()
    schemathesis(service, "--include-method", "GET", "-H", f"Authorization: Bearer {viewer.token}")
