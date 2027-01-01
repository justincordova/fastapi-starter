from alembic import context
from sqlalchemy import create_engine
from sqlalchemy.pool import NullPool

from app.core.config import get_settings
from app.core.logging import setup_logging
from app.models import Base

if context.is_offline_mode():
    raise SystemExit("Offline migrations are not supported.")

# Tests pass the URL of their own database. Everything else uses DATABASE_URL.
url = context.config.attributes.get("database_url")
if url is None:
    settings = get_settings()
    setup_logging(settings)
    url = settings.database_url.get_secret_value()

# psycopg also works without async, which is all a migration needs.
engine = create_engine(url, poolclass=NullPool, hide_parameters=True)
with engine.connect() as connection:
    context.configure(connection=connection, target_metadata=Base.metadata)
    with context.begin_transaction():
        context.run_migrations()
