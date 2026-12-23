from fastapi import APIRouter, Depends, Request, Response

from . import schemas as sc
from .auth import Principal, require

router = APIRouter(prefix="/blockchain", tags=["blockchain-audit"])


def svc(request: Request):
    return request.app.state.audit_service


def _submitted(response: Response, tx: dict) -> dict:
    # 200 only once the receipt is confirmed; otherwise 202, or 502 for a failed transaction.
    response.status_code = {"CONFIRMED": 200, "FAILED": 502}.get(tx["status"], 202)
    return tx


@router.post("/papers")
def register_paper(body: sc.PaperIn, response: Response, s=Depends(svc),
                   p: Principal = Depends(require("paper"))):
    return _submitted(response, s.register_paper(p.user_id, **body.model_dump()))


@router.post("/fingerprints")
def register_fingerprint(body: sc.FingerprintIn, response: Response, s=Depends(svc),
                         p: Principal = Depends(require("fingerprint"))):
    return _submitted(response, s.register_fingerprint(p.user_id, **body.model_dump()))


@router.post("/fingerprints/{fingerprint_id}/revoke")
def revoke_fingerprint(fingerprint_id: sc.Id, response: Response, s=Depends(svc),
                       p: Principal = Depends(require("fingerprint"))):
    return _submitted(response, s.change_status(p.user_id, "fingerprint", fingerprint_id, "revoked"))


@router.post("/distributions")
def register_distribution(body: sc.DistributionIn, response: Response, s=Depends(svc),
                          p: Principal = Depends(require("distribution"))):
    return _submitted(response, s.register_distribution(p.user_id, **body.model_dump()))


@router.post("/distributions/{distribution_id}/status")
def distribution_status(distribution_id: sc.Id, body: sc.DistributionStatusIn, response: Response,
                        s=Depends(svc), p: Principal = Depends(require("distribution"))):
    return _submitted(response, s.change_status(p.user_id, "distribution", distribution_id, body.status))


@router.post("/events")
def record_event(body: sc.EventIn, response: Response, s=Depends(svc),
                 p: Principal = Depends(require("event"))):
    return _submitted(response, s.record_event(p.user_id, **body.model_dump()))


@router.get("/papers/{paper_id}", dependencies=[Depends(require("read"))])
def get_record(paper_id: sc.Id, s=Depends(svc)):
    return s.get_record(paper_id)


@router.get("/transactions/{tx_hash}", dependencies=[Depends(require("read"))])
def transaction_status(tx_hash: sc.Hash, s=Depends(svc)):
    return s.refresh(tx_hash if tx_hash.startswith("0x") else "0x" + tx_hash)


@router.post("/verify/paper", dependencies=[Depends(require("verify"))])
def verify_paper(body: sc.VerifyPaperIn, s=Depends(svc)):
    return s.audit_paper(body.paper_id, body.manifest_hash)


@router.get("/verify/distribution/{distribution_id}", dependencies=[Depends(require("verify"))])
def verify_distribution(distribution_id: sc.Id, s=Depends(svc)):
    return s.verify_one("distribution", distribution_id)


@router.get("/exams/{exam_id}/history", dependencies=[Depends(require("read"))])
def exam_history(exam_id: sc.Id, s=Depends(svc)):
    return s.exam_history(exam_id)


@router.get("/reports/{paper_id}", dependencies=[Depends(require("verify"))])
def report(paper_id: sc.Id, s=Depends(svc)):
    return s.audit_paper(paper_id)
