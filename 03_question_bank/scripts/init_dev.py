"""Create stand-in foundation tables. Run from the project root, before alembic."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from sqlalchemy import create_engine  # noqa: E402

from app import config  # noqa: E402

with create_engine(config.database_url()).begin() as connection:
    connection.exec_driver_sql(Path(__file__).with_name("dev_foundation.sql").read_text())
print("Development users and exams created.")
