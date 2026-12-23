"""Business logic: generation, application, registry lookup, verification and audit."""
from __future__ import annotations

import logging
from typing import Callable, TypeVar

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from . import models as m
from .config import Settings
from .storage import Storage
from .tokens import TOKEN_RE, VERSION, new_fingerprint_code, new_tracking_code, parse_tokens, sha256_hex
from .verification import Candidate, VerificationEngine
from .watermark import METHOD, WatermarkConfig, apply_watermark

log = logging.getLogger("sealedpaper.fingerprinting")
T = TypeVar("T")


class NotFound(Exception):
    pass


class Conflict(Exception):
    pass


class FingerprintService:
    def __init__(self, db: Session, settings: Settings, engine: VerificationEngine | None = None):
        self.db, self.settings = db, settings
        self.storage = Storage(settings.storage_dir)
        self.engine = engine or VerificationEngine(
            settings.secret, max_bytes=settings.max_upload_bytes,
            max_pages=settings.max_pages, max_raster_pages=settings.max_raster_pages)

    def _audit(self, event: str, actor: str, subject: str = "") -> None:
        self.db.add(m.AuditEvent(event_type=event, actor_user_id=actor, subject_id=subject))
        log.info("event=%s actor=%s subject=%s", event, actor, subject)  # no centre IDs or codes

    # ---- generation and application -------------------------------------------------
    def generate(self, *, paper_id: str, exam_id: str, centre_id: str, actor: str,
                 distribution_id: str = "", generation_id: str = "") -> m.FingerprintRecord:
        record = m.FingerprintRecord(
            paper_id=paper_id, exam_id=exam_id, centre_id=centre_id, distribution_id=distribution_id,
            fingerprint_code=new_fingerprint_code(), tracking_code=new_tracking_code(),
            fingerprint_method=METHOD, fingerprint_version=VERSION)
        try:
            self.db.add(record)
            self.db.flush()
            self.db.add(m.FingerprintAssignment(
                fingerprint_id=record.fingerprint_id, generation_id=generation_id,
                distribution_id=distribution_id, assigned_by=actor))
            self._audit("fingerprint_created", actor, record.fingerprint_id)
            self.db.commit()
        except IntegrityError as exc:
            self.db.rollback()
            raise Conflict("a fingerprint already exists for this paper, centre and distribution") from exc
        return record

    def apply(self, fingerprint_id: str, original: bytes, actor: str,
              config: WatermarkConfig | None = None) -> tuple[bytes, m.DocumentHash]:
        config = config or WatermarkConfig()
        # Row lock (PostgreSQL) serialises concurrent apply calls for one fingerprint.
        record = self.db.get(m.FingerprintRecord, fingerprint_id, with_for_update=True)
        if record is None:
            raise NotFound("fingerprint not found")
        if self.db.scalar(select(m.DocumentHash).filter_by(fingerprint_id=fingerprint_id)):
            self.db.rollback()
            raise Conflict("fingerprint already applied; download the stored copy instead")
        output, pages, warnings = apply_watermark(
            original, secret=self.settings.secret, code=record.fingerprint_code,
            tracking_code=record.tracking_code, config=config, centre_id=record.centre_id,
            max_bytes=self.settings.max_upload_bytes, max_pages=self.settings.max_pages)
        hashes = m.DocumentHash(fingerprint_id=fingerprint_id, original_sha256=sha256_hex(original),
                                output_sha256=sha256_hex(output))
        self.storage.save_original(hashes.original_sha256, original)
        # A file left by an earlier failed transaction has no hash row, so it is safe to replace.
        self.storage.delete_copy(fingerprint_id)
        self.storage.save_copy(fingerprint_id, output)
        self.db.add(hashes)
        self.db.add(m.WatermarkMetadata(fingerprint_id=fingerprint_id, config=config.model_dump(),
                                        page_count=pages, warnings=warnings))
        assignment = self.db.scalar(select(m.FingerprintAssignment).filter_by(fingerprint_id=fingerprint_id))
        assignment.status = "applied"
        self._audit("fingerprint_applied", actor, fingerprint_id)
        self.db.commit()
        return output, hashes

    def distribute(self, original: bytes, *, actor: str, config: WatermarkConfig | None = None,
                   **target) -> tuple[m.FingerprintRecord, bytes, m.DocumentHash]:
        """Generate + apply. Retrying after a failed apply reuses the unapplied record."""
        record = self.db.scalar(select(m.FingerprintRecord).filter_by(
            paper_id=target["paper_id"], exam_id=target["exam_id"], centre_id=target["centre_id"],
            distribution_id=target.get("distribution_id", "")))
        record = record or self.generate(actor=actor, **target)
        output, hashes = self.apply(record.fingerprint_id, original, actor, config)
        return record, output, hashes

    def fingerprint_then_encrypt(self, original: bytes, *, encrypt: Callable[[bytes, str], T],
                                 actor: str, **target) -> tuple[m.FingerprintRecord, T, m.DocumentHash]:
        """Integration point: the host encryptor receives the finished plaintext copy and its centre_id."""
        record, output, hashes = self.distribute(original, actor=actor, **target)
        return record, encrypt(output, record.centre_id), hashes

    def read_copy(self, fingerprint_id: str, actor: str) -> bytes:
        hashes = self.db.scalar(select(m.DocumentHash).filter_by(fingerprint_id=fingerprint_id))
        if hashes is None:
            raise NotFound("no fingerprinted copy")
        data = self.storage.read_copy(fingerprint_id)
        if sha256_hex(data) != hashes.output_sha256:
            raise Conflict("stored copy failed its integrity check")
        self._audit("copy_downloaded", actor, fingerprint_id)
        self.db.commit()
        return data

    # ---- registry -------------------------------------------------------------------
    def get(self, fingerprint_id: str, actor: str) -> m.FingerprintRecord:
        record = self.db.get(m.FingerprintRecord, fingerprint_id)
        if record is None:
            raise NotFound("fingerprint not found")
        self._audit("assignment_viewed", actor, fingerprint_id)
        self.db.commit()
        return record

    def list_by(self, actor: str, *, limit: int = 100, offset: int = 0, **filters) -> list[m.FingerprintRecord]:
        query = select(m.FingerprintRecord).filter_by(**filters).order_by(
            m.FingerprintRecord.creation_timestamp, m.FingerprintRecord.fingerprint_id)
        rows = list(self.db.scalars(query.limit(limit).offset(offset)))
        self._audit("assignments_listed", actor, next(iter(filters.values()), ""))
        self.db.commit()
        return rows

    def candidates(self, paper_id: str | None = None, exam_id: str | None = None) -> list[Candidate]:
        query = (select(m.FingerprintRecord, m.DocumentHash, m.WatermarkMetadata)
                 .join(m.DocumentHash, m.DocumentHash.fingerprint_id == m.FingerprintRecord.fingerprint_id)
                 .join(m.WatermarkMetadata, m.WatermarkMetadata.fingerprint_id == m.FingerprintRecord.fingerprint_id))
        if paper_id:
            query = query.where(m.FingerprintRecord.paper_id == paper_id)
        if exam_id:
            query = query.where(m.FingerprintRecord.exam_id == exam_id)
        return [Candidate(r.fingerprint_id, r.fingerprint_code, r.tracking_code, r.paper_id, r.exam_id,
                          r.centre_id, h.output_sha256, w.page_count)
                for r, h, w in self.db.execute(query)]

    # ---- verification ---------------------------------------------------------------
    def verify(self, data: bytes, actor: str, *, paper_id: str | None = None,
               exam_id: str | None = None) -> m.VerificationReport:
        result = self.engine.analyse(data, self.candidates(paper_id, exam_id))
        if paper_id or exam_id:
            result["limitations"].append("search was restricted to the supplied paper/examination")
        report = m.VerificationReport(requested_by=actor, outcome=result["outcome"],
                                      uploaded_sha256=result["integrity"]["uploaded_sha256"], report=result)
        self.db.add(report)
        self.db.flush()
        if result["fingerprint_id"]:
            for method in result["detection_method"]:
                self.db.add(m.DetectionEvent(report_id=report.report_id, method=method,
                                             fingerprint_id=result["fingerprint_id"],
                                             confidence=result["confidence_score"]))
            record = self.db.get(m.FingerprintRecord, result["fingerprint_id"])
            record.verification_status = "lead_only" if result["outcome"] == "weak_lead" else "detected"
        self._audit("verification_performed", actor, report.report_id)
        self.db.commit()
        return report

    def get_report(self, report_id: str, actor: str) -> m.VerificationReport:
        report = self.db.get(m.VerificationReport, report_id)
        if report is None:
            raise NotFound("report not found")
        self._audit("report_viewed", actor, report_id)
        self.db.commit()
        return report

    def compare(self, value: str, actor: str) -> dict:
        """Look up an already-extracted token, fingerprint code or tracking code."""
        value = value.strip()
        record, authenticated = None, False
        if TOKEN_RE.fullmatch(value):
            codes, _ = parse_tokens(self.settings.secret, value)
            if codes:
                authenticated = True
                record = self.db.scalar(select(m.FingerprintRecord).filter_by(fingerprint_code=codes.pop()))
        else:
            record = self.db.scalar(select(m.FingerprintRecord).where(
                (m.FingerprintRecord.fingerprint_code == value.lower())
                | (m.FingerprintRecord.tracking_code == value.upper())))
        self._audit("fingerprint_compared", actor, record.fingerprint_id if record else "")
        self.db.commit()
        return {
            "registered": record is not None, "token_authenticated": authenticated,
            **{k: getattr(record, k, None) for k in ("fingerprint_id", "paper_id", "exam_id", "centre_id")},
            "note": "A typed-in code is a registry lookup only; it is not evidence that a document contains it.",
        }
