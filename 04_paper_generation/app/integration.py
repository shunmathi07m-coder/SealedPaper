"""THE ONLY FILE TO EDIT when plugging into the existing backend.

Replace `Base`, `get_db` and `get_current_user` with the host application's own
objects (see docs/INTEGRATION.md). Nothing here issues or verifies credentials.
"""
from collections.abc import Iterator
from dataclasses import dataclass
from functools import lru_cache

from fastapi import Header, HTTPException
from sqlalchemy import Column, Integer, MetaData, Table, create_engine
from sqlalchemy.orm import DeclarativeBase, Session, sessionmaker

from app import config

NAMING = {
    "ix": "ix_%(column_0_label)s",
    "uq": "uq_%(table_name)s_%(column_0_name)s",
    "ck": "ck_%(table_name)s_%(constraint_name)s",
    "fk": "fk_%(table_name)s_%(column_0_name)s_%(referred_table_name)s",
    "pk": "pk_%(table_name)s",
}


class Base(DeclarativeBase):
    metadata = MetaData(naming_convention=NAMING)


# References to foundation tables owned by the existing backend. Only the primary
# key is declared, and only if the host's Base has not already defined the table.
for _name, _pk in (("users", "user_id"), ("exams", "exam_id")):
    if _name not in Base.metadata.tables:
        Table(_name, Base.metadata, Column(_pk, Integer, primary_key=True))


@lru_cache
def _session_factory() -> sessionmaker[Session]:
    engine = create_engine(config.database_url(), pool_pre_ping=True)
    return sessionmaker(engine, expire_on_commit=False)


def get_db() -> Iterator[Session]:
    with _session_factory()() as session:
        yield session


@dataclass(frozen=True)
class Principal:
    user_id: int
    role_id: int | None
    role_name: str


def get_current_user(
    x_user_id: int | None = Header(default=None),
    x_role: str | None = Header(default=None),
) -> Principal:
    """Placeholder for the existing authentication dependency.

    It refuses every request unless QB_DEV_AUTH=true, in which case it trusts
    the X-User-Id / X-Role headers. Never enable that outside local development.
    """
    if not config.dev_auth_enabled():
        raise HTTPException(503, "Authentication module is not connected")
    if x_user_id is None or not x_role:
        raise HTTPException(401, "Not authenticated")
    return Principal(user_id=x_user_id, role_id=None, role_name=x_role)
