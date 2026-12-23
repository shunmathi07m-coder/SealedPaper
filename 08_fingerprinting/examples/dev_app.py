"""LOCAL DEVELOPMENT ONLY: stand-in authentication so the module can be tried on its own.

Never deploy this. In production, override the dependencies with the host's own (INTEGRATION.md).
    uvicorn examples.dev_app:app --env-file .env
"""
import hmac
import os

from fastapi import FastAPI, Header, HTTPException
from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from sealedpaper_fingerprinting import deps
from sealedpaper_fingerprinting.router import router

if os.environ.get("SEALEDPAPER_DEV") != "1":
    raise RuntimeError("dev_app requires SEALEDPAPER_DEV=1 and must not be used in production")

engine = create_engine(os.environ["DATABASE_URL"], pool_pre_ping=True)


def get_db():
    with Session(engine, expire_on_commit=False) as session:
        yield session


def get_user(authorization: str = Header("")) -> deps.Principal:
    token = authorization.removeprefix("Bearer ")
    for variable, user, role in (("DEV_ADMIN_TOKEN", "dev-admin", "admin"),
                                 ("DEV_INVESTIGATOR_TOKEN", "dev-investigator", "investigator")):
        expected = os.environ.get(variable, "")
        if len(expected) >= 16 and hmac.compare_digest(token.encode(), expected.encode()):
            return deps.Principal(user, frozenset({role}))
    raise HTTPException(401, "invalid token")


app = FastAPI(title="SealedPaper fingerprinting (development)")
app.include_router(router)
app.dependency_overrides[deps.get_db] = get_db
app.dependency_overrides[deps.get_current_user] = get_user
app.dependency_overrides[deps.get_assignment_authorizer] = lambda: (lambda user, target: True)  # dev only
