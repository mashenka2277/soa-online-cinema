"""profile-service: точка входу."""
from cinema_common.app import create_app

from .api.routes import router
from .infrastructure.repository import SCHEMA

app = create_app(title="Profile Service", api_prefix="/api/profiles", routers=[router], schema_sql=SCHEMA)
