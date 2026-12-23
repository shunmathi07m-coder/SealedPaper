from alembic import context
from sqlalchemy import create_engine

from app import config
from app.integration import Base
from app.papergen.models import OWN_TABLES
from app.qbank import models as _qbank  # noqa: F401  (foreign key targets)

VERSION_TABLE = "alembic_version_papergen"


def include_object(obj, name, type_, reflected, compare_to):
    return name in OWN_TABLES if type_ == "table" else True


engine = create_engine(config.database_url())
with engine.connect() as connection:
    context.configure(connection=connection, target_metadata=Base.metadata,
                      include_object=include_object, version_table=VERSION_TABLE)
    with context.begin_transaction():
        context.run_migrations()
