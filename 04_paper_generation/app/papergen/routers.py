import json

from fastapi import APIRouter, Depends, Query, Response
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.integration import Principal, get_db
from app.papergen import service
from app.papergen.models import Blueprint, Paper
from app.papergen.permissions import Perm, has, require
from app.papergen.schemas import BlueprintConfig, GenerateRequest, VerifyRequest
from app.papergen.seeds import SeedProvider, get_seed_provider, parse_seed
from app.qbank.errors import EnvelopeRoute, QBankError, ok

router = APIRouter(route_class=EnvelopeRoute, tags=["Paper Generation"])


def blueprint_out(db: Session, b: Blueprint, version: int | None = None) -> dict:
    version = version or b.version
    config = service.load_config(db, b.blueprint_id, version)
    return {"blueprint_id": b.blueprint_id, "version": version, "latest_version": b.version,
            **config.model_dump(mode="json")}


@router.post("/blueprints", status_code=201)
def create_blueprint(body: BlueprintConfig, db: Session = Depends(get_db),
                     user: Principal = Depends(require(Perm.BLUEPRINT_WRITE))):
    return ok(blueprint_out(db, service.save_blueprint(db, body, user)))


@router.put("/blueprints/{blueprint_id}")
def update_blueprint(blueprint_id: int, body: BlueprintConfig, db: Session = Depends(get_db),
                     user: Principal = Depends(require(Perm.BLUEPRINT_WRITE))):
    return ok(blueprint_out(db, service.save_blueprint(db, body, user, blueprint_id)))


@router.get("/blueprints/{blueprint_id}")
def get_blueprint(blueprint_id: int, version: int | None = Query(None, ge=1),
                  db: Session = Depends(get_db),
                  _: Principal = Depends(require(Perm.BLUEPRINT_READ))):
    return ok(blueprint_out(db, service.get_blueprint(db, blueprint_id), version))


@router.post("/blueprints/{blueprint_id}/validate")
def validate_blueprint(blueprint_id: int, db: Session = Depends(get_db),
                       _: Principal = Depends(require(Perm.BLUEPRINT_READ))):
    return ok(service.check_blueprint(db, blueprint_id))


@router.post("/blueprints/{blueprint_id}/papers", status_code=201)
def generate(blueprint_id: int, body: GenerateRequest, db: Session = Depends(get_db),
             user: Principal = Depends(require(Perm.GENERATE)),
             provider: SeedProvider | None = Depends(get_seed_provider)):
    """count=1 generates one paper; a larger count generates distinct variants."""
    seed = parse_seed(body.seed.get_secret_value()) if body.seed else None
    if seed is None and body.seed_reference:
        if provider is None:
            raise QBankError(422, "no_seed_provider", "Supply seed with this seed_reference")
        seed = provider.get_seed(body.seed_reference)
    papers = service.generate(
        db, blueprint_id, user, count=body.count, shuffle_options=body.shuffle_options,
        distinct_by=body.distinct_by, seed=seed, seed_reference=body.seed_reference)
    return ok([service.summary(p) for p in papers])


@router.get("/papers")
def history(exam_id: int | None = None, blueprint_id: int | None = None,
            batch_id: str | None = None, page: int = Query(1, ge=1, le=1_000_000),
            page_size: int = Query(20, ge=1, le=100), db: Session = Depends(get_db),
            _: Principal = Depends(require(Perm.PAPER_READ))):
    stmt = select(Paper)
    for column, value in ((Paper.exam_id, exam_id), (Paper.blueprint_id, blueprint_id),
                          (Paper.batch_id, batch_id)):
        if value is not None:
            stmt = stmt.where(column == value)
    total = db.scalar(select(func.count()).select_from(stmt.subquery()))
    rows = db.scalars(stmt.order_by(Paper.created_at.desc(), Paper.blueprint_id, Paper.set_number)
                      .offset((page - 1) * page_size).limit(page_size))
    return ok([service.summary(p) for p in rows],
              {"page": page, "page_size": page_size, "total": total})


@router.get("/papers/{paper_id}")
def get_paper(paper_id: str, response: Response, include_answers: bool = False,
              db: Session = Depends(get_db),
              user: Principal = Depends(require(Perm.PAPER_READ))):
    if include_answers and not has(user, Perm.PAPER_ANSWERS):
        raise QBankError(403, "forbidden", "You may not view answers")
    response.headers["Cache-Control"] = "no-store"
    return ok(service.paper_content(db, service.get_paper(db, paper_id), include_answers))


@router.get("/papers/{paper_id}/manifest")
def get_manifest(paper_id: str, db: Session = Depends(get_db),
                 _: Principal = Depends(require(Perm.PAPER_READ))):
    return ok(service.manifest(db, service.get_paper(db, paper_id)))


@router.get("/papers/{paper_id}/manifest/export")
def export_manifest(paper_id: str, db: Session = Depends(get_db),
                    _: Principal = Depends(require(Perm.PAPER_READ))):
    paper = service.get_paper(db, paper_id)
    content = json.dumps(service.manifest(db, paper), sort_keys=True, indent=2)
    return Response(content, media_type="application/json", headers={
        "Content-Disposition": f'attachment; filename="manifest_{paper.paper_id}.json"',
        "Cache-Control": "no-store"})


@router.post("/papers/{paper_id}/verify")
def verify(paper_id: str, body: VerifyRequest, db: Session = Depends(get_db),
           _: Principal = Depends(require(Perm.GENERATE))):
    seed = parse_seed(body.seed.get_secret_value())
    return ok(service.verify(db, service.get_paper(db, paper_id), seed))
