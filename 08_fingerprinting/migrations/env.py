"""Own version table, so these migrations never interfere with the host application's history."""
import os

from alembic import context
from sqlalchemy import create_engine, pool

from sealedpaper_fingerprinting.models import Base

URL = os.environ["DATABASE_URL"]
OPTIONS = dict(target_metadata=Base.metadata, version_table="fp_alembic_version",
               include_name=lambda name, type_, parents: type_ != "table" or name.startswith("fp_"))


def run() -> None:
    if context.is_offline_mode():
        context.configure(url=URL, literal_binds=True, **OPTIONS)
        with context.begin_transaction():
            context.run_migrations()
        return
    with create_engine(URL, poolclass=pool.NullPool).connect() as connection:
        context.configure(connection=connection, **OPTIONS)
        with context.begin_transaction():
            context.run_migrations()


run()
