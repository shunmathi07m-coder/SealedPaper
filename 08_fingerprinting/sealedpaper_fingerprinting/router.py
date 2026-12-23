"""FastAPI router. Mount with app.include_router(router)."""
from __future__ import annotations

from contextlib import contextmanager

from fastapi import APIRouter, Depends, File, Form, HTTPException, Query, Response, UploadFile
from pydantic import ValidationError
from sqlalchemy.orm import Session

from . import deps
from .config import Settings
from .schemas import CompareIn, FingerprintOut, Target
from .service import Conflict, FingerprintService, NotFound
from .validation import InvalidPDF
from .watermark import WatermarkConfig

router = APIRouter(prefix="/fingerprinting", tags=["fingerprinting"])
Admin = Depends(deps.require_admin)
Investigator = Depends(deps.require_investigator)
Reader = Depends(deps.require_admin_or_investigator)


def service(db: Session = Depends(deps.get_db),
            settings: Settings = Depends(deps.get_settings)) -> FingerprintService:
    return FingerprintService(db, settings)


Svc = Depends(service)


@contextmanager
def errors():
    try:
        yield
    except NotFound as e:
        raise HTTPException(404, str(e)) from e
    except Conflict as e:
        raise HTTPException(409, str(e)) from e
    except InvalidPDF as e:
        raise HTTPException(422, str(e)) from e


def read_upload(file: UploadFile, limit: int) -> bytes:
    data = file.file.read(limit + 1)
    if len(data) > limit:
        raise HTTPException(413, "file exceeds the size limit")
    return data


def parse_config(raw: str | None) -> WatermarkConfig:
    try:
        return WatermarkConfig.model_validate_json(raw) if raw else WatermarkConfig()
    except ValidationError as e:
        raise HTTPException(422, "invalid watermark configuration") from e


def authorise(check, user, target: Target) -> None:
    if not check(user, target):
        raise HTTPException(403, "centre is not authorised for this paper")


def pdf_response(data: bytes, fingerprint_id: str, digest: str | None = None) -> Response:
    headers = {"X-Fingerprint-ID": fingerprint_id, "Cache-Control": "no-store",
               "Content-Disposition": f'attachment; filename="{fingerprint_id}.pdf"'}
    if digest:
        headers["X-Document-SHA256"] = digest
    return Response(data, media_type="application/pdf", headers=headers)


@router.post("/fingerprints", response_model=FingerprintOut, status_code=201)
def generate(target: Target, user=Admin, svc=Svc, check=Depends(deps.get_assignment_authorizer)):
    authorise(check, user, target)
    with errors():
        return svc.generate(actor=user.user_id, **target.model_dump())


@router.post("/fingerprints/{fingerprint_id}/apply")
def apply(fingerprint_id: str, file: UploadFile = File(...), config: str | None = Form(None),
          user=Admin, svc=Svc, check=Depends(deps.get_assignment_authorizer)):
    with errors():
        record = svc.get(fingerprint_id, user.user_id)
        authorise(check, user, Target(**{k: getattr(record, k) for k in
                                         ("paper_id", "exam_id", "centre_id", "distribution_id")}))
        data = read_upload(file, svc.settings.max_upload_bytes)
        output, hashes = svc.apply(fingerprint_id, data, user.user_id, parse_config(config))
    return pdf_response(output, fingerprint_id, hashes.output_sha256)


@router.post("/distribute")
def distribute(file: UploadFile = File(...), paper_id: str = Form(...), exam_id: str = Form(...),
               centre_id: str = Form(...), distribution_id: str = Form(""),
               generation_id: str = Form(""), config: str | None = Form(None),
               user=Admin, svc=Svc, check=Depends(deps.get_assignment_authorizer)):
    try:
        target = Target(paper_id=paper_id, exam_id=exam_id, centre_id=centre_id,
                        distribution_id=distribution_id, generation_id=generation_id)
    except ValidationError as e:
        raise HTTPException(422, "invalid identifiers") from e
    authorise(check, user, target)
    cfg = parse_config(config)
    data = read_upload(file, svc.settings.max_upload_bytes)
    with errors():
        record, output, hashes = svc.distribute(data, actor=user.user_id, config=cfg, **target.model_dump())
    return pdf_response(output, record.fingerprint_id, hashes.output_sha256)


@router.get("/fingerprints/{fingerprint_id}", response_model=FingerprintOut)
def get_assignment(fingerprint_id: str, user=Reader, svc=Svc):
    with errors():
        return svc.get(fingerprint_id, user.user_id)


@router.get("/fingerprints/{fingerprint_id}/copy")
def download_copy(fingerprint_id: str, user=Admin, svc=Svc):
    with errors():
        return pdf_response(svc.read_copy(fingerprint_id, user.user_id), fingerprint_id)


@router.get("/examinations/{exam_id}/fingerprints", response_model=list[FingerprintOut])
def by_exam(exam_id: str, limit: int = Query(100, ge=1, le=500), offset: int = Query(0, ge=0),
            user=Reader, svc=Svc):
    return svc.list_by(user.user_id, exam_id=exam_id, limit=limit, offset=offset)


@router.get("/centres/{centre_id}/fingerprints", response_model=list[FingerprintOut])
def by_centre(centre_id: str, limit: int = Query(100, ge=1, le=500), offset: int = Query(0, ge=0),
              user=Reader, svc=Svc):
    return svc.list_by(user.user_id, centre_id=centre_id, limit=limit, offset=offset)


@router.post("/verifications", status_code=201)
def verify(file: UploadFile = File(...), paper_id: str | None = Form(None),
           exam_id: str | None = Form(None), user=Investigator, svc=Svc):
    data = read_upload(file, svc.settings.max_upload_bytes)
    with errors():
        report = svc.verify(data, user.user_id, paper_id=paper_id, exam_id=exam_id)
    return {"report_id": report.report_id, **report.report}


@router.get("/verifications/{report_id}")
def get_report(report_id: str, user=Investigator, svc=Svc):
    with errors():
        report = svc.get_report(report_id, user.user_id)
    return {"report_id": report.report_id, **report.report}


@router.post("/compare")
def compare(body: CompareIn, user=Investigator, svc=Svc):
    return svc.compare(body.value, user.user_id)
