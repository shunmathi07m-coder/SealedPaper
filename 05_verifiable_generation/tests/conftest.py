import os
import pathlib

import pytest
from alembic import command
from alembic.config import Config
from helpers import Harness
from sqlalchemy import create_engine
from sqlalchemy.orm import Session
from sqlalchemy.pool import StaticPool

from sealedpaper_vg import models

ROOT = pathlib.Path(__file__).resolve().parents[1]
PG = os.environ.get("VG_TEST_DATABASE_URL")  # a DISPOSABLE PostgreSQL database


@pytest.fixture
def db_session():
    if PG:
        config = Config(str(ROOT / "alembic.ini"))
        config.set_main_option("script_location", str(ROOT / "migrations"))
        os.environ["DATABASE_URL"] = PG
        command.upgrade(config, "head")
        engine = create_engine(PG)
    else:
        engine = create_engine("sqlite://", poolclass=StaticPool,
                               connect_args={"check_same_thread": False})
        models.Base.metadata.create_all(engine)
    with Session(engine, expire_on_commit=False) as session:
        yield session
    if PG:
        command.downgrade(config, "base")
    engine.dispose()


@pytest.fixture
def h(db_session):
    return Harness(db_session)
