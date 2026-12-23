from alembic import context
from sqlalchemy import create_engine

from app import config
from app.integration import Base
from app.qbank import models  # noqa: F401  (registers the tables)

FOUNDATION = {"users", "exams", "roles"}
VERSION_TABLE = "alembic_version_qbank"  # separate from the host's history


def include_object(obj, name, type_, reflected, compare_to):
    if type_ == "table":
        return name not in FOUNDATION and (not reflected or name in Base.metadata.tables)
    return True


engine = create_engine(config.database_url())
with engine.connect() as connection:
    context.configure(connection=connection, target_metadata=Base.metadata,
                      include_object=include_object, version_table=VERSION_TABLE)
    with context.begin_transaction():
        context.run_migrations()
