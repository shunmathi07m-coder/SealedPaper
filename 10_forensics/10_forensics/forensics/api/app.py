"""FastAPI layer. Start with: uvicorn forensics.api.app:create_app --factory"""
from __future__ import annotations

from fastapi import APIRouter, Depends, FastAPI, File, Header, HTTPException, Request, UploadFile
from fastapi.responses import JSONResponse, Response
from pydantic import BaseModel, Field

from ..config import Settings
from ..domain import ForensicsError, Principal
from ..ports import load
from ..service import InvestigationService


class ReviewIn(BaseModel):
    note: str = Field(min_length=1, max_length=2000)


def build_router(service: InvestigationService, current_user) -> APIRouter:
    """Mount in an existing app; current_user is a dependency returning a Principal."""
    r = APIRouter(prefix="/forensics", tags=["forensics"])
    User = Depends(current_user)

    @r.post("/investigations", status_code=201)
    def upload(file: UploadFile = File(...), user: Principal = User):
        return service.upload(user, file.filename or "", file.file)

    @r.get("/investigations")
    def history(limit: int = 50, offset: int = 0, user: Principal = User):
        return service.list_investigations(user, limit, offset)

    @r.post("/investigations/{iid}/analyse")
    def analyse(iid: str, user: Principal = User):
        return service.analyse(user, iid)

    @r.get("/investigations/{iid}/status")
    def status(iid: str, user: Principal = User):
        return service.status(user, iid)

    @r.get("/investigations/{iid}/evidence")
    def evidence(iid: str, user: Principal = User):
        return service.evidence(user, iid)

    @r.get("/investigations/{iid}/fingerprint")
    def fingerprint(iid: str, user: Principal = User):
        return service.fingerprint_results(user, iid)

    @r.post("/investigations/{iid}/blockchain")
    def blockchain(iid: str, user: Principal = User):
        return service.recheck_blockchain(user, iid)

    @r.get("/investigations/{iid}/findings")
    def findings(iid: str, user: Principal = User):
        return service.findings(user, iid)

    @r.get("/investigations/{iid}/activity")
    def activity(iid: str, user: Principal = User):
        return service.history(user, iid)

    @r.post("/investigations/{iid}/review", status_code=204)
    def review(iid: str, body: ReviewIn, user: Principal = User):
        service.review(user, iid, body.note)

    @r.post("/investigations/{iid}/reports", status_code=201)
    def make_report(iid: str, user: Principal = User):
        return service.generate_report(user, iid)

    @r.get("/reports/{report_id}")
    def download(report_id: str, user: Principal = User):
        data, _ = service.download_report(user, report_id)
        return Response(data, media_type="application/pdf", headers={
            "Content-Disposition": f'attachment; filename="report-{report_id}.pdf"',
            "Cache-Control": "no-store", "X-Content-Type-Options": "nosniff"})

    return r


def create_app(service: InvestigationService | None = None, current_user=None) -> FastAPI:
    settings = service.settings if service else Settings.from_env()
    if service is None:
        from ..db.repository import SqlAlchemyRepository
        from ..verification import web3_tx_checker

        if not settings.database_url:
            raise RuntimeError("FORENSICS_DATABASE_URL is required")
        service = InvestigationService(
            settings, SqlAlchemyRepository(settings.database_url),
            load(settings.fingerprint_factory)() if settings.fingerprint_factory else None,
            load(settings.blockchain_factory)() if settings.blockchain_factory else None,
            web3_tx_checker(settings.web3_rpc_url) if settings.web3_rpc_url else None)
    if current_user is None:
        if not settings.auth_provider:
            raise RuntimeError("FORENSICS_AUTH_PROVIDER is required")
        provider = load(settings.auth_provider)

        def current_user(authorization: str | None = Header(default=None)) -> Principal:
            principal = provider(authorization)
            if principal is None:
                raise HTTPException(401, "authentication required")
            return principal

    app = FastAPI(title="SealedPaper Forensics", version="1.0.0")

    @app.middleware("http")
    async def limit_body(request: Request, call_next):
        # Early rejection; the store enforces the real limit while streaming.
        length = request.headers.get("content-length", "")
        if length.isdigit() and int(length) > settings.max_upload_bytes + 65536:
            return JSONResponse({"detail": "request too large"}, status_code=413)
        return await call_next(request)

    @app.exception_handler(ForensicsError)
    async def forensic_error(request: Request, exc: ForensicsError):
        return JSONResponse({"detail": str(exc)}, status_code=exc.status_code)

    app.include_router(build_router(service, current_user))
    return app
