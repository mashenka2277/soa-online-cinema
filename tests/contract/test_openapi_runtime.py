"""MDA: код сервісу відповідає контракту (PSM), а документація сервісу - це сам контракт."""
import json

import pytest
import yaml
from support import REPO

SERVICES = {"profile": "profiles", "catalog": "catalog", "subscription": "subscriptions", "billing": "billing",
            "viewing": "viewing", "recommendation": "recommendations", "notification": "notifications"}
FASTAPI_SCHEMAS = {"HTTPValidationError", "ValidationError"}  # службові схеми FastAPI


def contract(service: str) -> dict:
    return yaml.safe_load((REPO / f"contracts/openapi/{service}.yaml").read_text())


def operations(spec: dict) -> set[tuple[str, str, str]]:
    return {(path, method, op["operationId"]) for path, item in spec["paths"].items()
            for method, op in item.items() if method != "parameters"}


@pytest.mark.parametrize("service", SERVICES)
def test_routes_match_contract(api, service):
    """Схема, яку FastAPI будує з роутів, = контракт: шляхи, методи, operationId, назви схем."""
    expected = contract(service)
    runtime = api.get(f"/api/{SERVICES[service]}/openapi.runtime.json").json()
    assert operations(runtime) == operations(expected)
    # Моделі запитів і відповідей згенеровано з контракту: їх назви - зі схем контракту
    runtime_schemas = set(runtime.get("components", {}).get("schemas", {})) - FASTAPI_SCHEMAS
    assert runtime_schemas <= set(expected["components"]["schemas"]), runtime_schemas - set(
        expected["components"]["schemas"])


@pytest.mark.parametrize("service", SERVICES)
def test_docs_serve_contract(api, service):
    """/openapi.json (Swagger UI) віддає контракт без змін (ключі YAML на кшталт 200 у JSON - рядки)."""
    assert api.get(f"/api/{SERVICES[service]}/openapi.json").json() == json.loads(json.dumps(contract(service)))
