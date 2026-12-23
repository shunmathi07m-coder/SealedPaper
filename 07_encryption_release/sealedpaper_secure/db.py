from functools import lru_cache

from sqlalchemy import create_engine
from sqlalchemy.orm import Session, sessionmaker

from .config import get_settings


@lru_cache
def _factory() -> sessionmaker:
    url = get_settings().database_url
    if not url.startswith("postgresql"):
        raise RuntimeError("SealedPaper requires PostgreSQL")
    return sessionmaker(create_engine(url, pool_pre_ping=True), expire_on_commit=False)


def get_session():
    with _factory()() as session:
        yield session
