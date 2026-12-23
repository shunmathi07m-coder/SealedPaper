from alembic import context
from sqlalchemy import create_engine

from sealedpaper_secure.config import get_settings
from sealedpaper_secure.models import Base

options = dict(target_metadata=Base.metadata, version_table="enc_alembic_version",
               include_name=lambda name, kind, parents: kind != "table" or name in Base.metadata.tables)
if context.is_offline_mode():
    context.configure(url=get_settings().database_url, literal_binds=True, **options)
    with context.begin_transaction():
        context.run_migrations()
else:
    with create_engine(get_settings().database_url).connect() as connection:
        context.configure(connection=connection, **options)
        with context.begin_transaction():
            context.run_migrations()
