"""Local demonstration server with synthetic data. NOT for production.

Needs DATABASE_URL (migrated), the SEALEDPAPER_* keys and VG_DEV_TOKENS, e.g.
{"<random token>": {"user_id": "controller", "permissions": ["vg:commit", "vg:generate", "vg:read"]}}
Run: uvicorn scripts.dev_app:app
"""
import hmac
import json
import os

from fastapi import Depends, FastAPI, Header
from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from sealedpaper_vg import api
from sealedpaper_vg.config import Settings
from sealedpaper_vg.devdata import sample_bank, sample_blueprint
from sealedpaper_vg.interfaces import GenerationRecord, InMemoryRepository, Principal
from sealedpaper_vg.service import VerifiableGenerationService

settings = Settings.from_env()
tokens = json.loads(os.environ["VG_DEV_TOKENS"])
engine = create_engine(os.environ["DATABASE_URL"])
repo = InMemoryRepository()
repo.snapshots[("QB-DEMO", "1")] = sample_bank()
repo.blueprints[("BP-DEMO", "1")] = sample_blueprint()


def principal(authorization: str = Header(default="")) -> Principal:
    for token, data in tokens.items():
        if hmac.compare_digest(authorization.encode(), f"Bearer {token}".encode()):
            return Principal(data["user_id"], frozenset(data["permissions"]))
    raise api.Unauthenticated("invalid or missing token")


def service():
    with Session(engine, expire_on_commit=False) as session:
        yield VerifiableGenerationService(session, repo, settings)


app = FastAPI(title="SealedPaper verifiable generation (development)")
api.install(app)
app.dependency_overrides[api.get_principal] = principal
app.dependency_overrides[api.get_service] = service


@app.post("/dev/generations/{generation_id}/generate", status_code=201)
def dev_generate(generation_id: str, p: Principal = Depends(api.require("vg:generate")),
                 svc: VerifiableGenerationService = Depends(service)):
    """Stands in for Account 4's engine writing its generation record."""
    row = svc._seed_row(generation_id)
    from sealedpaper_vg.models import RandomnessSession
    s = svc.db.get(RandomnessSession, row.session_id)
    order = svc.generate_question_order(generation_id)
    repo.generations[generation_id] = GenerationRecord(generation_id, s.exam_id, s.paper_id, order)
    return {"generation_id": generation_id, "question_count": len(order)}
