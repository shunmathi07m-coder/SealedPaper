import os

from alembic import context
from sqlalchemy import create_engine

from blockchain_audit.models import Base

url = context.config.get_main_option("sqlalchemy.url") or os.environ["DATABASE_URL"]
engine = create_engine(url)
with engine.connect() as connection:
    # Separate version table so this cannot collide with the host backend's migrations.
    context.configure(connection=connection, target_metadata=Base.metadata,
                      version_table="alembic_version_blockchain")
    with context.begin_transaction():
        context.run_migrations()
