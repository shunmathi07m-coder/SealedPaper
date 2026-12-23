"""New tables only (prefix fp_). Host identifiers are stored as strings without creating host tables."""
from __future__ import annotations

import uuid
from datetime import datetime, timezone

from sqlalchemy import JSON, DateTime, Float, ForeignKey, Integer, String, UniqueConstraint
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column


class Base(DeclarativeBase):
    pass


def new_id() -> str:
    return str(uuid.uuid4())


def now() -> datetime:
    return datetime.now(timezone.utc)


def pk() -> Mapped[str]:
    return mapped_column(String(36), primary_key=True, default=new_id)


def ts() -> Mapped[datetime]:
    return mapped_column(DateTime(timezone=True), default=now, nullable=False)


def ext(index: bool = True) -> Mapped[str]:
    return mapped_column(String(64), nullable=False, index=index)


def fp_fk(**kw) -> Mapped[str]:
    return mapped_column(String(36), ForeignKey("fp_records.fingerprint_id", ondelete="RESTRICT"), **kw)


class FingerprintRecord(Base):
    __tablename__ = "fp_records"
    __table_args__ = (UniqueConstraint("paper_id", "exam_id", "centre_id", "distribution_id",
                                       name="uq_fp_records_target"),)
    fingerprint_id: Mapped[str] = pk()
    paper_id: Mapped[str] = ext()
    exam_id: Mapped[str] = ext()
    centre_id: Mapped[str] = ext()
    distribution_id: Mapped[str] = mapped_column(String(64), nullable=False, default="")
    fingerprint_code: Mapped[str] = mapped_column(String(16), nullable=False, unique=True)
    tracking_code: Mapped[str] = mapped_column(String(14), nullable=False, unique=True)
    fingerprint_method: Mapped[str] = mapped_column(String(64), nullable=False)
    fingerprint_version: Mapped[int] = mapped_column(Integer, nullable=False)
    creation_timestamp: Mapped[datetime] = ts()
    verification_status: Mapped[str] = mapped_column(String(24), nullable=False, default="unverified")


class FingerprintAssignment(Base):
    __tablename__ = "fp_assignments"
    assignment_id: Mapped[str] = pk()
    fingerprint_id: Mapped[str] = fp_fk(nullable=False, unique=True)
    generation_id: Mapped[str] = mapped_column(String(64), nullable=False, default="")
    distribution_id: Mapped[str] = mapped_column(String(64), nullable=False, default="", index=True)
    assigned_by: Mapped[str] = ext()  # host user_id
    assigned_at: Mapped[datetime] = ts()
    status: Mapped[str] = mapped_column(String(16), nullable=False, default="generated")


class WatermarkMetadata(Base):
    __tablename__ = "fp_watermarks"
    watermark_id: Mapped[str] = pk()
    fingerprint_id: Mapped[str] = fp_fk(nullable=False, unique=True)
    config: Mapped[dict] = mapped_column(JSON, nullable=False)
    page_count: Mapped[int] = mapped_column(Integer, nullable=False)
    warnings: Mapped[list] = mapped_column(JSON, nullable=False, default=list)
    created_at: Mapped[datetime] = ts()


class DocumentHash(Base):
    __tablename__ = "fp_document_hashes"
    hash_id: Mapped[str] = pk()
    fingerprint_id: Mapped[str] = fp_fk(nullable=False, unique=True)
    original_sha256: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    output_sha256: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    created_at: Mapped[datetime] = ts()


class VerificationReport(Base):
    __tablename__ = "fp_verification_reports"
    report_id: Mapped[str] = pk()
    requested_by: Mapped[str] = ext()
    uploaded_sha256: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    outcome: Mapped[str] = mapped_column(String(32), nullable=False)
    report: Mapped[dict] = mapped_column(JSON, nullable=False)
    created_at: Mapped[datetime] = ts()


class DetectionEvent(Base):
    __tablename__ = "fp_detection_events"
    event_id: Mapped[str] = pk()
    report_id: Mapped[str] = mapped_column(String(36), ForeignKey("fp_verification_reports.report_id"),
                                           nullable=False, index=True)
    fingerprint_id: Mapped[str] = fp_fk(nullable=False, index=True)
    method: Mapped[str] = mapped_column(String(48), nullable=False)
    confidence: Mapped[float] = mapped_column(Float, nullable=False)
    created_at: Mapped[datetime] = ts()


class AuditEvent(Base):
    __tablename__ = "fp_audit_events"
    event_id: Mapped[str] = pk()
    event_type: Mapped[str] = mapped_column(String(48), nullable=False, index=True)
    actor_user_id: Mapped[str] = ext()
    subject_id: Mapped[str] = mapped_column(String(64), nullable=False, default="", index=True)
    created_at: Mapped[datetime] = ts()
