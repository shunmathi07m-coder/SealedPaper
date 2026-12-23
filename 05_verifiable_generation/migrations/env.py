import os

from alembic import context
from sqlalchemy import create_engine

from sealedpaper_vg.models import Base

url = os.environ.get("DATABASE_URL") or context.config.get_main_option("sqlalchemy.url")
options = dict(target_metadata=Base.metadata, version_table="alembic_version_sealedpaper_vg",
               include_name=lambda name, type_, parent: type_ != "table" or name.startswith("vg_"))

if context.is_offline_mode():
    context.configure(url=url, literal_binds=True, **options)
    with context.begin_transaction():
        context.run_migrations()
else:
    with create_engine(url).connect() as connection:
        context.configure(connection=connection, **options)
        with context.begin_transaction():
            context.run_migrations()
