"""Dependencies the host application overrides. Every one fails closed until it is wired up."""
from __future__ import annotations

from dataclasses import dataclass
from functools import lru_cache
from typing import Callable

from fastapi import Depends, HTTPException

from .config import Settings


@dataclass(frozen=True)
class Principal:
    user_id: str
    roles: frozenset[str]


def _not_wired(name: str):
    raise HTTPException(503, f"fingerprinting module is not integrated: override {name}")


def get_db():
    _not_wired("get_db")


def get_current_user() -> Principal:
    _not_wired("get_current_user")


def get_assignment_authorizer() -> Callable[..., bool]:
    """Return f(principal, target) -> bool: is this centre authorised for this paper/distribution?"""
    _not_wired("get_assignment_authorizer")


@lru_cache
def get_settings() -> Settings:
    return Settings.from_env()


def require_roles(*allowed: str):
    def check(user: Principal = Depends(get_current_user)) -> Principal:
        if not user.roles & set(allowed):
            raise HTTPException(403, "insufficient permission")
        return user
    return check


require_admin = require_roles("admin")
require_investigator = require_roles("investigator")
require_admin_or_investigator = require_roles("admin", "investigator")
