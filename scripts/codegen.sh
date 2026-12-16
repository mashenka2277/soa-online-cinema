#!/usr/bin/env bash
# Генерація Pydantic-моделей з контрактів (MDA: PSM -> код)
set -euo pipefail
cd "$(dirname "$0")/.."

options=(
    --output-model-type pydantic_v2.BaseModel
    --target-python-version 3.12
    --formatters ruff-format ruff-check
    --use-standard-collections --use-union-operator --use-annotated --field-constraints
    --use-subclass-enum --capitalise-enum-members
    --use-field-description --collapse-root-models
    --strict-nullable --set-default-enum-member
    --disable-timestamp
)

# REST API сервісів (OpenAPI 3.1)
for spec in contracts/openapi/*.yaml; do
    svc=$(basename "$spec" .yaml)
    out="services/${svc}-service/${svc}_service/generated/models.py"
    datamodel-codegen --input "$spec" --input-file-type openapi --output "$out" "${options[@]}"
    echo "$spec -> $out"
done

# Події й команди (AsyncAPI 3.0)
spec=contracts/asyncapi/cinema-events.yaml
out=common/cinema_common/generated/events.py
python - "$spec" <<'EOF' | datamodel-codegen --input-file-type jsonschema --output "$out" "${options[@]}"
import json, sys, yaml

doc = yaml.safe_load(open(sys.argv[1]))
messages = [m["payload"]["$ref"] for m in doc["components"]["messages"].values()]
schema = {
    "title": "CinemaMessage",
    "oneOf": [{"$ref": ref} for ref in messages],
    "$defs": doc["components"]["schemas"],
}
print(json.dumps(schema).replace("#/components/schemas/", "#/$defs/"))
EOF
echo "$spec -> $out"
