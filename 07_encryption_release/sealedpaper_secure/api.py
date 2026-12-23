from fastapi import APIRouter, Depends, Query, Request, Response
from pydantic import ValidationError
from sqlalchemy.orm import Session
from starlette.concurrency import run_in_threadpool

from .auth import Principal, get_principal
from .config import Settings, get_settings
from .db import get_session
from .errors import InvalidInput, TooLarge
from .keys import KeyProvider, get_key_provider
from .schemas import (ApprovalRequest, AuditHistory, Decision, EncryptionMetadata, Grant,
                      ReleaseConfig, ReleaseStatus, Revocation, Rotation, SourceDocument)
from .service import SecureService, utcnow

router = APIRouter(prefix="/api/v1/secure", tags=["encryption and release"])


def get_clock():
    return utcnow


def get_service(session: Session = Depends(get_session), settings: Settings = Depends(get_settings),
                keys: KeyProvider = Depends(get_key_provider), clock=Depends(get_clock)):
    return SecureService(session, settings, keys, clock)


Who = Depends(get_principal)
Service = Depends(get_service)


@router.post("/documents", response_model=EncryptionMetadata, status_code=201,
             openapi_extra={"requestBody": {"required": True, "content": {
                 "application/pdf": {"schema": {"type": "string", "format": "binary"}}}}})
async def encrypt(request: Request, document_id: str, paper_id: str, exam_id: str,
                  generation_id: str, document_hash: str, who: Principal = Who,
                  service: SecureService = Service):
    # Raw body, not multipart: multipart uploads can spool plaintext to temporary files.
    data = bytearray()
    async for chunk in request.stream():
        data.extend(chunk)
        if len(data) > service.settings.max_pdf_bytes:
            raise TooLarge("PDF exceeds the size limit")
    try:
        source = SourceDocument(document_id=document_id, paper_id=paper_id, exam_id=exam_id,
                                generation_id=generation_id, document_hash=document_hash)
    except ValidationError:
        raise InvalidInput("Invalid document identifiers or hash") from None
    return await run_in_threadpool(service.encrypt, who, source, bytes(data))


@router.get("/documents/{encryption_id}", response_model=EncryptionMetadata)
def metadata(encryption_id: str, who: Principal = Who, service: SecureService = Service):
    return service.metadata(who, encryption_id)


@router.put("/documents/{encryption_id}/release-policy", response_model=ReleaseStatus)
def configure(encryption_id: str, body: ReleaseConfig, who: Principal = Who,
              service: SecureService = Service):
    return service.configure(who, encryption_id, body)


@router.post("/documents/{encryption_id}/approval-requests", response_model=ReleaseStatus)
def request_approval(encryption_id: str, body: ApprovalRequest, who: Principal = Who,
                     service: SecureService = Service):
    return service.request_approval(who, encryption_id, body.policy_version)


@router.post("/documents/{encryption_id}/approvals", response_model=ReleaseStatus)
def decide(encryption_id: str, body: Decision, who: Principal = Who,
           service: SecureService = Service):
    return service.decide(who, encryption_id, body)


@router.post("/documents/{encryption_id}/release", response_model=ReleaseStatus)
def manual_release(encryption_id: str, who: Principal = Who, service: SecureService = Service):
    return service.manual_release(who, encryption_id)


@router.get("/documents/{encryption_id}/release-status", response_model=ReleaseStatus)
def status(encryption_id: str, who: Principal = Who, service: SecureService = Service):
    return service.status(who, encryption_id)


@router.post("/documents/{encryption_id}/access-grants", response_model=Grant, status_code=201)
def authorise(encryption_id: str, who: Principal = Who, service: SecureService = Service):
    return service.authorise(who, encryption_id)


@router.post("/access-grants/{grant_id}/download", response_class=Response,
             responses={200: {"content": {"application/pdf": {}}}})
def download(grant_id: str, who: Principal = Who, service: SecureService = Service):
    paper_id, data = service.download(who, grant_id)
    return Response(data, media_type="application/pdf", headers={
        "Content-Disposition": f'attachment; filename="{paper_id}.pdf"',
        "Cache-Control": "no-store", "X-Content-Type-Options": "nosniff"})


@router.post("/documents/{encryption_id}/revocations", response_model=ReleaseStatus)
def revoke(encryption_id: str, body: Revocation, who: Principal = Who,
           service: SecureService = Service):
    return service.revoke(who, encryption_id, body)


@router.post("/documents/{encryption_id}/rotate", response_model=EncryptionMetadata)
def rotate(encryption_id: str, body: Rotation, who: Principal = Who,
           service: SecureService = Service):
    return service.rotate(who, encryption_id, body.mode)


@router.get("/audit", response_model=AuditHistory)
def audit(encryption_id: str | None = Query(None, max_length=36),
          limit: int = Query(100, ge=1, le=500), offset: int = Query(0, ge=0),
          who: Principal = Who, service: SecureService = Service):
    return service.history(who, encryption_id, limit, offset)
