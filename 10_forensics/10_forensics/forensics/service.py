"""Investigation workflow. Permissions are enforced here, not only in the API."""
from __future__ import annotations

import hashlib
import os
from typing import BinaryIO

from . import analysis, report, scoring
from .config import Settings
from .domain import (ATTRIBUTION_NOTICE, Conflict, IntegrityError, NotFound,
                     OUTCOME_CONFIRMED, OUTCOME_INTEGRITY_FAILED,
                     OUTCOME_PROBABLE, Principal, ValidationError, check_uuid,
                     new_id, now_iso, require_investigator, require_reader, verify_chain)
from .ports import NotConfiguredFingerprint
from .storage import EvidenceStore, safe_display_name
from .verification import verify_commitments


class InvestigationService:
    def __init__(self, settings: Settings, repo, fingerprint=None, blockchain=None, tx_checker=None):
        self.settings, self.repo = settings, repo
        self.fingerprint = fingerprint or NotConfiguredFingerprint()
        self.blockchain, self.tx_checker = blockchain, tx_checker
        self.store = EvidenceStore(settings)

    def _get(self, investigation_id: str) -> dict:
        inv = self.repo.get_investigation(check_uuid(investigation_id))
        if inv is None:
            raise NotFound("investigation not found")
        return inv

    def _analysis(self, investigation_id: str) -> dict:
        result = self.repo.latest_analysis(investigation_id)
        if result is None:
            raise Conflict("analysis has not been completed")
        return result

    def upload(self, user: Principal, filename: str, stream: BinaryIO) -> dict:
        require_investigator(user)
        investigation_id, evidence_id = new_id(), new_id()
        saved = self.store.save(evidence_id, filename, stream)
        inv = {"investigation_id": investigation_id, "evidence_id": evidence_id,
               "investigator_id": user.user_id, "original_filename": safe_display_name(filename),
               "uploaded_file_hash": saved["sha256"], "size_bytes": saved["size"],
               "media_type": saved["media_type"], "extension": saved["extension"],
               "paper_id": None, "exam_id": None, "centre_id": None, "fingerprint_id": None,
               "generation_id": None, "analysis_status": "UPLOADED", "outcome": None,
               "confidence_score": None, "created_at": now_iso()}
        self.repo.add_investigation(inv)
        self.repo.add_activity(investigation_id, "EVIDENCE_UPLOADED", user.user_id,
                               {"evidence_id": evidence_id, "size": saved["size"]})
        self.repo.add_activity(investigation_id, "FILE_HASHED", user.user_id,
                               {"sha256": saved["sha256"]})
        return inv

    def analyse(self, user: Principal, investigation_id: str) -> dict:
        require_investigator(user)
        inv = self._get(investigation_id)
        if not self.repo.claim_for_analysis(investigation_id):
            raise Conflict("analysis is already running")
        log = lambda action, details: self.repo.add_activity(
            investigation_id, action, user.user_id, details)
        try:
            log("ANALYSIS_STARTED", {})
            result = self._run(inv, log)
        except Exception as exc:
            failed = OUTCOME_INTEGRITY_FAILED if isinstance(exc, IntegrityError) else None
            self.repo.update_investigation(investigation_id, analysis_status="FAILED",
                                           outcome=failed, confidence_score=None, paper_id=None,
                                           exam_id=None, centre_id=None, fingerprint_id=None,
                                           generation_id=None)
            log("ANALYSIS_FAILED", {"error": type(exc).__name__})
            raise
        return result

    def _run(self, inv: dict, log) -> dict:
        iid = inv["investigation_id"]
        limitations: list[str] = []
        with self.store.working_copy(inv["evidence_id"], inv["uploaded_file_hash"],
                                     inv["extension"]) as path:
            document = analysis.analyse(path, inv["media_type"], self.settings)
            try:
                fp = self.fingerprint.verify(path, inv["media_type"])
                matches, found = [], {}
                for d in fp.detections:
                    found[d.fingerprint_id] = self.fingerprint.find_assignments(d.fingerprint_id)
                    matches += [(d, a) for a in found[d.fingerprint_id]]
                performed = fp.performed
                limitations += fp.limitations
                for d in fp.detections:
                    limitations += d.limitations
            except Exception as exc:
                fp, matches, performed = None, [], False
                limitations.append(f"Fingerprint module failed ({type(exc).__name__}).")
        detections = list(fp.detections) if fp else []
        log("FINGERPRINT_CHECKED", {"performed": performed,
                                    "detected": [d.fingerprint_id for d in detections]})

        assignments = list({a: None for _, a in matches})
        reference = assignments[0] if len(assignments) == 1 else None
        checks = list(document["checks"])
        blockchain: list[dict] = []
        if reference:
            checks += analysis.compare_with_reference(document, inv["uploaded_file_hash"], reference)
        for a in assignments:
            blockchain += verify_commitments(a, self.blockchain, self.settings.min_confirmations,
                                             self.tx_checker)
        log("BLOCKCHAIN_VERIFIED", {"statuses": [b["status"] for b in blockchain]})

        assessment = scoring.assess(
            fingerprint_performed=performed, detections=detections, matches=matches,
            checks=checks, blockchain=blockchain,
            distribution_consistent=reference.distribution_consistent if reference else None)
        limitations += [f"Check not performed: {c['name']} ({c['detail']})."
                        for c in checks if not c["performed"]]
        limitations += [f"Blockchain {b['record_type']}: {b['status']} ({b['detail']})."
                        for b in blockchain if b["status"] != "VERIFIED"]
        limitations += ["Alteration heuristics are uncalibrated and can give false results.",
                        ATTRIBUTION_NOTICE]

        supported = reference if assessment["outcome"] in (
            OUTCOME_CONFIRMED, OUTCOME_PROBABLE) else None
        result = {
            "analysis_id": new_id(), "investigation_id": iid, "completed_at": now_iso(),
            "document": document["document"], "checks": checks, "blockchain": blockchain,
            "banner": getattr(self.fingerprint, "report_banner", None),
            "matches": [{"fingerprint_id": d.fingerprint_id, "method": d.method,
                         "quality": d.quality, "authenticated": d.authenticated,
                         "paper_id": a.paper_id, "centre_id": a.centre_id} for d, a in matches],
            "detections": [{"fingerprint_id": d.fingerprint_id, "method": d.method,
                            "quality": d.quality, "authenticated": d.authenticated}
                           for d in detections],
            "assessment": assessment, "limitations": list(dict.fromkeys(limitations)),
        }
        self.repo.add_analysis(result)
        self.repo.update_investigation(
            iid, analysis_status="COMPLETED", outcome=assessment["outcome"],
            confidence_score=assessment["score"],
            **{k: getattr(supported, k, None) for k in
               ("paper_id", "exam_id", "centre_id", "fingerprint_id", "generation_id")})
        log("ANALYSIS_COMPLETED", {"analysis_id": result["analysis_id"],
                                   "outcome": assessment["outcome"]})
        return result

    # read operations
    def status(self, user, investigation_id):
        require_reader(user)
        inv = self._get(investigation_id)
        return {k: inv[k] for k in ("investigation_id", "analysis_status", "outcome",
                                    "confidence_score")}

    def evidence(self, user, investigation_id):
        require_reader(user)
        inv = self._get(investigation_id)
        self.repo.add_activity(investigation_id, "EVIDENCE_METADATA_VIEWED", user.user_id, {})
        return inv

    def findings(self, user, investigation_id):
        require_reader(user)
        self._get(investigation_id)
        result = self._analysis(investigation_id)
        self.repo.add_activity(investigation_id, "FINDINGS_VIEWED", user.user_id, {})
        return result

    def fingerprint_results(self, user, investigation_id):
        f = self.findings(user, investigation_id)
        return {"detections": f["detections"], "matches": f["matches"],
                "outcome": f["assessment"]["outcome"]}

    def recheck_blockchain(self, user, investigation_id):
        """Re-query the chain for the recorded matches; stored findings are unchanged."""
        require_investigator(user)
        self._get(investigation_id)
        ids = {m["fingerprint_id"] for m in self._analysis(investigation_id)["matches"]}
        rows = []
        for fid in sorted(ids):
            for a in self.fingerprint.find_assignments(fid):
                rows += verify_commitments(a, self.blockchain, self.settings.min_confirmations,
                                           self.tx_checker)
        self.repo.add_activity(investigation_id, "BLOCKCHAIN_VERIFIED", user.user_id,
                               {"statuses": [r["status"] for r in rows]})
        return rows

    def history(self, user, investigation_id):
        require_reader(user)
        self._get(investigation_id)
        entries = self.repo.list_activity(investigation_id)
        return {"chain_valid": verify_chain(entries), "entries": entries}

    def list_investigations(self, user, limit=50, offset=0):
        require_reader(user)
        return self.repo.list_investigations(max(1, min(limit, 200)), max(0, offset))

    def review(self, user, investigation_id, note: str):
        require_investigator(user)
        self._get(investigation_id)
        self._analysis(investigation_id)
        if not note.strip() or len(note) > 2000:
            raise ValidationError("review note must be 1-2000 characters")
        self.repo.add_activity(investigation_id, "INVESTIGATOR_REVIEW", user.user_id,
                               {"note": note.strip()})

    # reports
    def generate_report(self, user, investigation_id) -> dict:
        require_investigator(user)
        inv = self._get(investigation_id)
        if inv["analysis_status"] != "COMPLETED":
            raise Conflict("analysis has not been completed")
        result = self._analysis(investigation_id)
        self.store.verify(inv["evidence_id"], inv["uploaded_file_hash"])
        report_id, generated = new_id(), now_iso()
        self.repo.add_activity(investigation_id, "REPORT_GENERATED", user.user_id,
                               {"report_id": report_id})
        entries = self.repo.list_activity(investigation_id)
        path = self.store.report_path(report_id)
        report.render(path, inv, result, entries, verify_chain(entries), report_id, generated)
        os.chmod(path, 0o400)
        record = {"report_id": report_id, "investigation_id": investigation_id,
                  "analysis_id": result["analysis_id"], "generated_by": user.user_id,
                  "sha256": hashlib.sha256(path.read_bytes()).hexdigest(),
                  "created_at": generated}
        self.repo.add_report(record)
        return record

    def download_report(self, user, report_id):
        require_reader(user)
        record = self.repo.get_report(check_uuid(report_id))
        if record is None:
            raise NotFound("report not found")
        data = self.store.report_path(report_id).read_bytes()
        if hashlib.sha256(data).hexdigest() != record["sha256"]:
            raise IntegrityError("stored report hash has changed")
        self.repo.add_activity(record["investigation_id"], "REPORT_DOWNLOADED", user.user_id,
                               {"report_id": report_id})
        return data, record
