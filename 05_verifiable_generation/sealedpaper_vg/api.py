"""FastAPI router. The host overrides `get_principal` and `get_service`; both fail closed."""
from fastapi import APIRouter, Depends, FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse

from . import schemas as s
from .errors import Forbidden, VGError
from .interfaces import Principal
from .service import VerifiableGenerationService

router = APIRouter(prefix="/vg/v1", tags=["verifiable-generation"])


class Unauthenticated(VGError):
    status_code, code = 401, "unauthenticated"


def get_principal() -> Principal:
    raise Unauthenticated("authentication is not configured")


def get_service() -> VerifiableGenerationService:
    raise RuntimeError("override get_service in the host application")


def require(permission: str):
    def dependency(principal: Principal = Depends(get_principal)) -> Principal:
        if permission not in principal.permissions:
            raise Forbidden(f"missing permission {permission}")
        return principal
    return dependency


Svc = Depends(get_service)


def _commitment(row, key):
    return {"commitment_id": row.id, key: getattr(row, key), "version": row.version,
            "sha256": row.content_hash, "committed_at": row.created_at.isoformat()}


def _session(row):
    return {"session_id": row.id, "generation_id": row.generation_id, "status": row.status,
            "server_commitment": row.server_commitment, "attempt_number": row.attempt_number,
            "context": row.context, "failure_reason": row.failure_reason,
            "commit_deadline": row.commit_deadline.isoformat(),
            "reveal_deadline": row.reveal_deadline.isoformat() if row.reveal_deadline else None,
            "released_at": row.released_at.isoformat() if row.released_at else None}


@router.post("/question-bank-commitments", status_code=201)
def create_bank(body: s.BankCommitIn, p=Depends(require("vg:commit")), svc=Svc):
    return _commitment(svc.commit_question_bank(p, body.question_bank_id, body.version), "question_bank_id")


@router.post("/blueprint-commitments", status_code=201)
def create_blueprint(body: s.BlueprintCommitIn, p=Depends(require("vg:commit")), svc=Svc):
    return _commitment(svc.commit_blueprint(p, body.blueprint_id, body.version), "blueprint_id")


@router.post("/randomness/sessions", status_code=201)
def publish(body: s.SessionIn, p=Depends(require("vg:generate")), svc=Svc):
    return _session(svc.publish_randomness_commitment(p, **body.model_dump()))


@router.get("/randomness/sessions/{session_id}")
def read_session(session_id: s.Identifier, p=Depends(require("vg:read")), svc=Svc):
    return _session(svc.get_session(p, session_id))


@router.post("/randomness/sessions/{session_id}/contributions", status_code=201)
def contribute(session_id: s.Identifier, body: s.ContributionIn, p=Depends(require("vg:contribute")), svc=Svc):
    row = svc.submit_entropy_commitment(p, session_id, body.commitment, body.signature)
    return {"contribution_id": row.id, "session_id": row.session_id, "commitment": row.commitment}


@router.post("/randomness/sessions/{session_id}/reveal")
def reveal(session_id: s.Identifier, body: s.RevealIn, p=Depends(require("vg:contribute")), svc=Svc):
    return {"status": svc.reveal_contribution(p, session_id, bytes.fromhex(body.entropy)).status}


@router.post("/randomness/sessions/{session_id}/seed", status_code=201)
def derive(session_id: s.Identifier, p=Depends(require("vg:generate")), svc=Svc):
    row = svc.derive_seed(p, session_id)
    return {"seed_id": row.seed_id, "generation_id": row.generation_id,
            "seed_commitment": row.commitment, "derived_at": row.derived_at.isoformat()}


@router.post("/randomness/sessions/{session_id}/audit-release")
def release(session_id: s.Identifier, p=Depends(require("vg:audit-release")), svc=Svc):
    return _session(svc.release_for_audit(p, session_id))


def _manifest(row):
    return {"manifest": row.manifest, "manifest_signature": row.signature}


@router.post("/generations/{generation_id}/manifest", status_code=201)
def create_manifest(generation_id: s.Identifier, p=Depends(require("vg:generate")), svc=Svc):
    return _manifest(svc.create_manifest(p, generation_id))


@router.get("/generations/{generation_id}/manifest")
def get_manifest(generation_id: s.Identifier, p=Depends(require("vg:audit")), svc=Svc):
    return _manifest(svc.get_manifest(p, generation_id))


@router.get("/public/manifests/{generation_id}")
def public_manifest(generation_id: s.Identifier, svc=Svc):
    return svc.public_manifest(generation_id)


@router.get("/generations/{generation_id}/audit-bundle")
def bundle(generation_id: s.Identifier, p=Depends(require("vg:audit")), svc=Svc):
    return svc.audit_bundle(p, generation_id)


@router.post("/generations/{generation_id}/verify", status_code=201)
def verify(generation_id: s.Identifier, body: s.VerifyIn | None = None,
           p=Depends(require("vg:audit")), svc=Svc):
    row = svc.verify(p, generation_id, body.expected_manifest_hash if body else None)
    return {"report_id": row.id, **row.report}


@router.get("/verification-reports/{report_id}")
def report(report_id: s.Identifier, p=Depends(require("vg:audit")), svc=Svc):
    row = svc.get_report(p, report_id)
    return {"report_id": row.id, **row.report}


def install(app: FastAPI):
    """Mount the router and its error handlers on the host application."""
    app.include_router(router)

    @app.exception_handler(VGError)
    def handle(_: Request, exc: VGError):
        return JSONResponse({"error": exc.code, "message": exc.message}, status_code=exc.status_code)

    @app.exception_handler(RequestValidationError)
    def invalid(_: Request, exc: RequestValidationError):
        # The default handler echoes the input, which could contain secret entropy.
        return JSONResponse({"error": "validation_error", "details": [
            {"loc": [str(x) for x in e["loc"]], "message": e["msg"]} for e in exc.errors()]},
            status_code=422)
