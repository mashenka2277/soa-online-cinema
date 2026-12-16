"""MDA: OpenAPI запущеного сервісу відповідає контракту (PSM) - шляхи, методи, operationId, схеми."""
import pytest
import yaml
from support import REPO

SERVICES = {"profile": "profiles", "catalog": "catalog", "subscription": "subscriptions", "billing": "billing",
            "viewing": "viewing", "recommendation": "recommendations", "notification": "notifications"}
FASTAPI_SCHEMAS = {"HTTPValidationError", "ValidationError"}  # службові схеми FastAPI


def operations(spec: dict) -> set[tuple[str, str, str]]:
    return {(path, method, op["operationId"]) for path, item in spec["paths"].items()
            for method, op in item.items() if method != "parameters"}


@pytest.mark.parametrize("service", SERVICES)
def test_runtime_matches_contract(api, service):
    contract = yaml.safe_load((REPO / f"contracts/openapi/{service}.yaml").read_text())
    runtime = api.get(f"/api/{SERVICES[service]}/openapi.json").json()
    assert operations(runtime) == operations(contract)
    # Моделі відповідей і запитів згенеровано з контракту: їх назви - зі схем контракту
    runtime_schemas = set(runtime.get("components", {}).get("schemas", {})) - FASTAPI_SCHEMAS
    assert runtime_schemas <= set(contract["components"]["schemas"]), runtime_schemas - set(
        contract["components"]["schemas"])
