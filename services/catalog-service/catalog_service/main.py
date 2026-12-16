"""catalog-service: точка входу."""
from cinema_common.app import create_app

from .api.routes import router
from .application.movies import seed
from .infrastructure.repository import SCHEMA

app = create_app(title="Catalog Service", api_prefix="/api/catalog", routers=[router], schema_sql=SCHEMA,
                 on_startup=seed)
